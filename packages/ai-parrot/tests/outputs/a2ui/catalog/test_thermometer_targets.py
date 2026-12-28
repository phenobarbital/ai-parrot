"""FEAT-1091: the ``thermometer-targets`` gate — Chart targetField / categoryHeader / targetStrip."""

from __future__ import annotations

import pytest

from parrot.models.outputs import StructuredChartConfig
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
PROPS = {"targetField", "categoryHeader", "targetStrip"}
GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)


def _chart(**kw) -> Component:
    return Component.model_validate({"id": "c", "component": "Chart", "type": "bar", "x": "k", "y": ["v"], **kw})


def _strip(**kw):
    out, findings = strip_unknown_props([_chart(**kw)], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    comp = out[0]
    comp = comp if isinstance(comp, dict) else comp.model_dump(by_alias=True, exclude_none=True)
    return comp, findings


@pytest.fixture
def gate_closed(monkeypatch):
    """The 1.8.0 production state: every FEAT-1091 gate closed (the closed path stays tested)."""
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0)
    yield
    clear_model_cache()


@pytest.fixture
def gate_open(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MICRO_CHARTS, ix.THERMOMETER_TARGETS})
    yield
    clear_model_cache()


def test_fields_validate_with_aliases():
    cfg = StructuredChartConfig.model_validate(
        {
            "type": "bar",
            "x": "k",
            "y": ["v"],
            "variant": "thermometer",
            "targetField": "t",
            "categoryHeader": True,
            "targetStrip": True,
        }
    )
    assert (cfg.target_field, cfg.category_header, cfg.target_strip) == ("t", True, True)


def test_gate_constants_and_production_state():
    assert ix.THERMOMETER_TARGETS == "thermometer-targets"
    assert set(ix.THERMOMETER_TARGET_PROPS) == PROPS
    assert ix.THERMOMETER_TARGETS in ix.ENABLED_FEATURES  # open since catalog 1.9.0 (navigator-svelte FEAT-1171)


def test_full_schema_carries_the_props():
    assert PROPS <= set(CHART_SCHEMA["properties"])


def test_gate_closed_strips_props(gate_closed):
    offered = ix.offered_schema("Chart", CHART_SCHEMA)
    assert not PROPS & set(offered["properties"])
    assert PROPS <= set(CHART_SCHEMA["properties"])  # the input is never mutated


def test_gate_closed_drops_props_from_a_component(gate_closed):
    comp, findings = _strip(variant="thermometer", targetField="t", targetStrip=True)
    assert not PROPS & set(comp)
    assert findings


def test_open_gate_offers_props(gate_open):
    assert PROPS <= set(ix.offered_schema("Chart", CHART_SCHEMA)["properties"])


def test_gate_needs_micro_charts(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({ix.THERMOMETER_TARGETS}))
    assert not ix._gate_open(ix.THERMOMETER_TARGETS)


def test_valid_props_kept_when_open(gate_open):
    comp, findings = _strip(variant="thermometer", targetField="t", categoryHeader=True, targetStrip=True)
    assert {"targetField", "categoryHeader", "targetStrip"} <= set(comp)
    assert not findings


def test_off_variant_soft_strip(gate_open):
    comp, findings = _strip(variant="ranked", targetField="t", categoryHeader=True)
    assert not PROPS & set(comp)
    assert len(findings) == 2


def test_target_strip_needs_target_field(gate_open):
    comp, findings = _strip(variant="thermometer", targetStrip=True)
    assert "targetStrip" not in comp
    assert len(findings) == 1
