"""FEAT-985 M5 — parity guide segments, layer summary and the fixture-only "Coverage map" example."""

from __future__ import annotations

import json
import re

import pytest

from parrot.outputs.a2ui.catalog import get_component, instructions_text, validate_envelope
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide
from parrot.outputs.a2ui.catalog.parrot.map import _layer_summary_text
from parrot.outputs.a2ui.models import CreateSurface

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
PARITY = frozenset({ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY})
COMPONENTS = ("Map", "Chart", "DataTable", "KPICard")
#: Terms only the parity segments may introduce; none may show while the gates are closed.
PARITY_TERMS = ("categoryOrder", "neutralValues", "intensityField", "markerShape", "legendPlacement",
                "baseLayerAttribution", "legendPosition", "seriesDomain", "also takes 'value-pct'", "groupSort", "`totalRow`",
                "`decimals`", "sparkline", "splitFields", "legendValues", "totalColumn", "`compare`", "us-insets")


@pytest.fixture
def gates(monkeypatch):
    def _set(features: frozenset[str]) -> None:
        clear_model_cache()
        monkeypatch.setattr(ix, "ENABLED_FEATURES", features)

    yield _set
    monkeypatch.undo()
    clear_model_cache()


def _text(name: str) -> str:
    return instructions_text(get_component(name).definition)


def test_closed_text_identical(gates):
    for features in (GATES_1_8_0, GATES_1_8_0 - {"overlays"}, GATES_1_8_0 | {ix.MAP_PARITY}):
        gates(features)
        if ix.MAP_PARITY in features:
            continue
        for name in COMPONENTS:
            text = _text(name)
            assert "⟦" not in text and not [t for t in PARITY_TERMS if t in text], (name, features)
        if "overlays" in features:
            assert "page and overlay filters do not narrow the map." in _text("Map")


def test_map_parity_segment_terms(gates):
    gates(GATES_1_8_0 | {ix.MAP_PARITY})
    text = _text("Map")
    for term in ("`label`", "`categoryOrder`", "`neutralValues`", "`intensityField`", "`markerShape`", "`toggle`",
                 "`visible`", "`aggregate`", "`legendPlacement`", "`baseLayerAttribution`", "`framing`", "theme roles"):
        assert term in text, term
    assert "do not narrow the map" not in text
    assert "targets" in text and "`splitFields`" not in text


def test_report_parity_segment_terms(gates):
    gates(GATES_1_8_0 | {ix.REPORT_PARITY})
    chart, table = _text("Chart"), _text("DataTable")
    for term in ("`categoryOrder`", "`neutralValues`", "`legendPosition`", "`seriesDomain`", "'value-pct'"):
        assert term in chart, term
    for term in ("`decimals`", "`groupSort`", "`totalRow`", "`totalLabel`"):
        assert term in table, term
    assert "`tone`" not in chart and "`totalColumn`" not in table


def test_dashboard_parity_segment_terms(gates):
    gates(GATES_1_8_0)
    assert "`sparkline`" not in _text("KPICard")
    gates(GATES_1_8_0 | {ix.DASHBOARD_PARITY})  # requires the other two: still hidden
    assert "`sparkline`" not in _text("KPICard")
    gates(GATES_1_8_0 | PARITY)
    assert "`sparkline`" in _text("KPICard")
    chart, table, map_text = _text("Chart"), _text("DataTable"), _text("Map")
    assert "`tone`" in chart and "`legendValues`" in chart
    for term in ("`measures`", "`delta`", "`totalColumn`", "'compare'", "`compare`"):
        assert term in table, term
    for term in ("`tone`", "`splitFields`", "`splitDomain`", "'us-insets'"):
        assert term in map_text, term


def test_no_colour_value_in_segments(gates):
    gates(GATES_1_8_0 | PARITY)
    for name in COMPONENTS:
        text = _text(name)
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", text) and "rgb(" not in text, name


def test_layer_summary_mentions_label_and_aggregate():
    summary = _layer_summary_text(
        {"layer": "states", "label": "Coverage", "regions": "us-states",
         "aggregate": {"hue": {"field": "h"}, "measures": {"a": {}, "b": {}}}}
    )
    assert summary == "states | name=Coverage | regions=us-states | aggregate=2 measures"
    assert "aggregate" not in _layer_summary_text({"layer": "l"})
    assert "name=" not in _layer_summary_text({"layer": "l", "labelField": "x"})


def test_guide_overlay_args_line(gates):
    gates(GATES_1_8_0)
    assert "`size`" not in build_guide(GATES_1_8_0)
    gates(GATES_1_8_0 | PARITY)
    guide = build_guide(GATES_1_8_0 | PARITY)
    assert "`size`" in guide and len(guide) <= GUIDE_MAX_CHARS
    assert "`size`" not in build_guide(GATES_1_8_0 | {ix.DASHBOARD_PARITY})


ROWS = [
    {"name": "state", "type": "string", "title": "State"}, {"name": "retailer", "type": "string", "title": "Retailer"},
    {"name": "stores", "type": "integer", "title": "Stores"}, {"name": "tied", "type": "integer", "title": "Tied"},
    {"name": "lat", "type": "number", "title": "Lat"}, {"name": "lon", "type": "number", "title": "Lon"},
]
COVERAGE_MAP = {
    "surfaceId": "main",
    "catalogId": DEFAULT_CATALOG_ID,
    "components": [
        {"id": "root", "component": "Column", "children": ["map", "donut"]},
        {
            "id": "map", "component": "Map", "title": "Coverage map", "legendPlacement": "side",
            "layers": [
                {"layer": "flags", "label": "Flags", "dataShape": "rows", "columns": ROWS, "colorField": "retailer",
                 "categoryOrder": ["A", "B"], "neutralValues": ["Other"], "markerShape": "flag", "toggle": True,
                 "data": {"path": "/stores"}},
                {"layer": "dots", "label": "Dots", "dataShape": "rows", "columns": ROWS, "colorField": "retailer",
                 "categoryOrder": ["A", "B"], "markerShape": "dot", "toggle": True, "visible": False,
                 "data": {"path": "/stores"}},
                {"layer": "states", "dataShape": "rows", "regions": "us-states", "regionField": "state",
                 "colorField": "retailer", "intensityField": "n", "columns": ROWS, "data": {"path": "/stores"},
                 "aggregate": {"hue": {"field": "retailer", "weight": "stores"},
                               "measures": {"n": {"aggregate": "sum", "field": "stores"}}}},
            ],
        },
        {"id": "donut", "component": "Chart", "type": "donut", "x": "retailer", "y": ["stores"],
         "categoryOrder": ["A", "B"], "neutralValues": ["Other"], "pointLabels": "value-pct", "legendPosition": "right",
         "data": {"path": "/stores"}},
    ],
    "dataModel": {"stores": [{"state": "TX", "retailer": "A", "stores": 3, "tied": 1, "lat": 30.0, "lon": -97.0}]},
}


def test_coverage_parity_example_open(gates):
    gates(GATES_1_8_0 | PARITY)
    envelope = CreateSurface.model_validate(COVERAGE_MAP)
    validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")
    cleaned, warnings = strip_unknown_props(
        COVERAGE_MAP["components"], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )
    assert warnings == []
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", json.dumps(COVERAGE_MAP))
