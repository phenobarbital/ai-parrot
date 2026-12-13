"""FEAT-977 TASK-6149: ``indicator`` format and grouped ``rowClick`` behind ``grouped-interactions``."""

from __future__ import annotations

import copy

import pytest

from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS, DATATABLE_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.models import Component, CreateSurface

LLM = ProducerOrigin.LLM
SET_FILTER = {"functionCall": {"call": "setFilter", "args": {"column": "region", "values": [{"path": "/$event/row/region"}]}}}
INDICATOR = {"kind": "indicator", "up": "good", "down": "bad"}
CROSS = frozenset({"cross-filter"})
OPEN = frozenset({"cross-filter", "grouped-interactions"})


def _table(**extra):
    base = {"id": "t", "component": "DataTable", "columns": [{"name": "a"}, {"name": "v"}]}
    base.update(extra)
    return Component.model_validate(base)


def _kinds(schema):
    return [b["properties"]["kind"]["const"] for b in schema["properties"]["formats"]["additionalProperties"]["oneOf"]]


def _row_click(comp):
    return validate_components([comp], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)


def test_gate_constant_and_production_state():
    assert ix.GROUPED_INTERACTIONS == "grouped-interactions" and "grouped-interactions" in ix.ENABLED_FEATURES  # opened in 1.8.0


def test_full_schema_carries_indicator():
    assert "indicator" in _kinds(DATATABLE_SCHEMA)


def test_offered_schema_closed_hides_indicator(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", CROSS)
    before = copy.deepcopy(DATATABLE_SCHEMA)
    assert _kinds(ix.offered_schema("DataTable", DATATABLE_SCHEMA)) == ["badge", "bar", "threshold", "heat"]
    assert DATATABLE_SCHEMA == before


def test_offered_schema_open_keeps_indicator(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", OPEN)
    assert "indicator" in _kinds(ix.offered_schema("DataTable", DATATABLE_SCHEMA))


def test_closed_gate_drops_indicator(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", CROSS)
    out, warns = strip_unknown_props(
        [_table(formats={"v": INDICATOR, "a": {"kind": "bar"}})], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )
    assert out[0].model_extra["formats"] == {"a": {"kind": "bar"}}
    assert [(w["code"], w["prop"], w["action"]) for w in warns] == [("INVALID_PROP_VALUE", "formats.v", "dropped")]


def test_open_gate_keeps_indicator(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", OPEN)
    out, warns = strip_unknown_props(
        [_table(formats={"v": INDICATOR})], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )
    assert out[0].model_extra["formats"] == {"v": INDICATOR} and warns == []


def test_closed_gate_grouped_row_click_rejected(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", CROSS)
    issues = _row_click(_table(variant="grouped", interactions={"rowClick": SET_FILTER}))
    assert issues[0]["code"] == "EVENT_NOT_EMITTED_BY_VARIANT"


def test_open_gate_accepts_grouped_row_click(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", OPEN)
    assert _row_click(_table(variant="grouped", interactions={"rowClick": SET_FILTER})) == []


@pytest.mark.parametrize("extra", [{"variant": "pivot"}, {"truncated": True}, {"totalRows": 500}])
def test_open_gate_still_rejects_pivot_and_paged(monkeypatch, extra):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", OPEN)
    issues = _row_click(_table(interactions={"rowClick": SET_FILTER}, **extra))
    assert issues[0]["code"] == "EVENT_NOT_EMITTED_BY_VARIANT"


def test_closed_instructions_keep_todays_sentence(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", CROSS)
    text = ix.render_instructions(DATATABLE_INSTRUCTIONS)
    assert (
        "it is emitted by the flat grid and by `variant` formatted; grouped and pivot emit nothing, nor does a "
        "server-paged or capped table (`truncated` or `totalRows` present)." in text
    )
    assert "indicator" not in text and "/$event/row" not in text
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    assert "rowClick" not in ix.render_instructions(DATATABLE_INSTRUCTIONS)


def test_open_instructions_name_indicator_and_event_contract(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", OPEN)
    text = ix.render_instructions(DATATABLE_INSTRUCTIONS)
    assert "indicator" in text and "/$event/row/region" in text
    assert "grouped and pivot emit nothing" not in text and "pivot emits nothing" in text


def test_render_instructions_conjunction(monkeypatch):
    text = "⟦a+!b|x⟧⟦a+b|y⟧⟦!a+b|z⟧"
    for enabled, expected in ((set(), ""), ({"a"}, "x"), ({"a", "b"}, "y"), ({"b"}, "z")):
        monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset(enabled))
        assert ix.render_instructions(text) == expected


def test_fixture_is_fixture_only_and_gated():
    example = EXAMPLES["grouped_indicator_click"]
    assert example["guide"] is False and example["requires"] == {"cross-filter", "grouped-interactions"}


def test_fixture_validates_with_all_features(enable_all_features):
    envelope = CreateSurface.model_validate(EXAMPLES["grouped_indicator_click"]["surface"]["createSurface"])
    validate_envelope(envelope, origin=LLM, props_mode="raise")


def test_fixture_fails_while_gate_closed(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", CROSS)
    envelope = CreateSurface.model_validate(EXAMPLES["grouped_indicator_click"]["surface"]["createSurface"])
    with pytest.raises(Exception):
        validate_envelope(envelope, origin=LLM, props_mode="raise")
