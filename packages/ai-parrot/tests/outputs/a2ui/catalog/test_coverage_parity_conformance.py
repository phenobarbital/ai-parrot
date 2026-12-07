"""FEAT-985 G5 — map-parity conformance (gate closed: UNKNOWN_PROP; open: one INVALID_PROP_VALUE per drop)."""

from __future__ import annotations

import copy

import pytest

from parrot.outputs.a2ui.catalog._conformance import _check_map_layers
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
ROWS = [
    {"name": "state", "type": "string"}, {"name": "retailer", "type": "string"}, {"name": "hue_region", "type": "string"},
    {"name": "stores", "type": "integer"}, {"name": "tied_stores", "type": "integer"},
    {"name": "tied_covered", "type": "integer"}, {"name": "manager_key", "type": "string"},
    {"name": "lat", "type": "number"}, {"name": "lon", "type": "number"},
]
REGION = {"regions": "us-states", "regionField": "state", "dataShape": "rows"}
AGGREGATE = {
    "hue": {"field": "hue_region", "weight": "stores"},
    "measures": {
        "stores": {"aggregate": "sum", "field": "stores"},
        "tied_pct": {"aggregate": "ratio", "numerator": "tied_covered", "denominator": "tied_stores"},
        "managers": {"aggregate": "countDistinct", "field": "manager_key"},
    },
}


@pytest.fixture
def map_parity(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | {ix.MAP_PARITY})


@pytest.fixture
def closed(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0)


def _run(map_props: dict | None = None, **layer):
    comp = {"id": "m", "component": "Map", "layers": [{"layer": "l", "columns": ROWS, **layer}], **(map_props or {})}
    findings: list = []
    _check_map_layers(comp, findings)
    return comp, findings


def _codes(findings) -> list[str]:
    return [f["code"] for f in findings]


def test_map_parity_closed_drops_unknown(closed):
    layer = {"label": "L", "categoryOrder": ["a"], "neutralValues": ["b"], "intensityField": "stores",
             "markerShape": "dot", "toggle": True, "visible": True, "aggregate": copy.deepcopy(AGGREGATE)}
    comp, findings = _run({"legendPlacement": "side", "baseLayerAttribution": "x", "framing": "geo"}, **layer)
    assert _codes(findings) == [UNKNOWN_PROP] * 11
    for key in (*ix.MAP_PARITY_LAYER_PROPS, *ix.MAP_PARITY_MAP_PROPS):
        assert key not in comp["layers"][0] and key not in comp


@pytest.mark.parametrize("phase", ["closed", "map_parity"])
def test_category_colors_not_in_contract(request, phase):
    request.getfixturevalue(phase)
    comp, findings = _run(colorField="retailer", categoryColors={"A": "#fff"})
    assert _codes(findings) == [UNKNOWN_PROP]
    assert "categoryColors" not in comp["layers"][0] and comp["layers"][0]["colorField"] == "retailer"


def test_category_order_needs_color_field(map_parity):
    comp, findings = _run(categoryOrder=["a"])
    assert _codes(findings) == [INVALID_PROP_VALUE] and "categoryOrder" not in comp["layers"][0]
    comp, findings = _run(categoryOrder=["a"], colorField="retailer")
    assert not findings and comp["layers"][0]["categoryOrder"] == ["a"]
    comp, findings = _run(neutralValues=["a"], splitFields=["retailer"])
    assert not findings


@pytest.mark.parametrize("key,cap", [("categoryOrder", 64), ("neutralValues", 8)])
def test_category_order_shape_and_cap(map_parity, key, cap):
    ok = [str(i) for i in range(cap)]
    comp, findings = _run(colorField="retailer", **{key: ok})
    assert not findings and comp["layers"][0][key] == ok
    for bad in ([str(i) for i in range(cap + 1)], ["a", "a"], [""], 3, [], ["a", 1]):
        comp, findings = _run(colorField="retailer", **{key: bad})
        assert _codes(findings) == [INVALID_PROP_VALUE], bad
        assert key not in comp["layers"][0]


def test_intensity_requires_regions_and_color_field(map_parity):
    comp, findings = _run(intensityField="stores", colorField="retailer")
    assert _codes(findings) == [INVALID_PROP_VALUE]  # point layer
    comp, findings = _run(intensityField="stores", **REGION)
    assert _codes(findings) == [INVALID_PROP_VALUE]  # no colorField / tone
    comp, findings = _run(intensityField="stores", valueField="stores", colorField="retailer", **REGION)
    assert "intensityField" not in comp["layers"][0] and "valueField" in comp["layers"][0]
    comp, findings = _run(intensityField="stores", tone="positive", **REGION)
    assert not findings and comp["layers"][0]["intensityField"] == "stores"
    comp, findings = _run(intensityField="stores", colorField="retailer", **REGION)
    assert not findings


def test_intensity_non_numeric_dropped(map_parity):
    comp, findings = _run(intensityField="retailer", colorField="retailer", **REGION)
    assert _codes(findings) == [INVALID_PROP_VALUE] and "intensityField" not in comp["layers"][0]


def test_marker_shape_on_region_dropped(map_parity):
    comp, findings = _run(markerShape="flag", colorField="retailer", **REGION)
    assert _codes(findings) == [INVALID_PROP_VALUE] and "markerShape" not in comp["layers"][0]
    comp, findings = _run(markerShape="flag")
    assert not findings
    comp, findings = _run(markerShape="pin")
    assert _codes(findings) == [INVALID_PROP_VALUE]


def test_visible_without_toggle_dropped(map_parity):
    comp, findings = _run(visible=False)
    assert _codes(findings) == [INVALID_PROP_VALUE] and "visible" not in comp["layers"][0]
    comp, findings = _run(visible=False, toggle=True, label="Layer")
    assert not findings
    comp, findings = _run(toggle="yes", label="")
    assert _codes(findings) == [INVALID_PROP_VALUE] * 2


def test_aggregate_fields_checked(map_parity):
    bad_hue = {**AGGREGATE, "hue": {"field": "nope"}}
    bad_ratio = {"measures": {"p": {"aggregate": "ratio", "numerator": "stores"}}}
    bad_sum = {"measures": {"p": {"aggregate": "sum"}}}
    bad_kind = {"measures": {"p": {"aggregate": "median", "field": "stores"}}}
    bad_col = {"measures": {"p": {"aggregate": "sum", "field": "nope"}}}
    for bad in (bad_hue, bad_ratio, bad_sum, bad_kind, bad_col, "x"):
        comp, findings = _run(aggregate=bad, **REGION)
        assert _codes(findings) == [INVALID_PROP_VALUE], bad
        assert "aggregate" not in comp["layers"][0]
    comp, findings = _run(aggregate=copy.deepcopy(AGGREGATE))  # no regions
    assert _codes(findings) == [INVALID_PROP_VALUE] and "aggregate" not in comp["layers"][0]


def test_aggregate_exposes_measure_names(map_parity):
    comp, findings = _run(
        aggregate=copy.deepcopy(AGGREGATE), colorField="hue_region", intensityField="tied_pct",
        labelField="regionName", tooltipTemplate="{regionName}: {tied_pct:.0%}", **REGION,
    )
    assert not findings
    layer = comp["layers"][0]
    assert {"aggregate", "colorField", "intensityField", "labelField", "tooltipTemplate"} <= set(layer)
    comp, findings = _run(aggregate=copy.deepcopy(AGGREGATE), valueField="stores", **REGION)
    assert not findings and comp["layers"][0]["valueField"] == "stores"
    comp, findings = _run(aggregate=copy.deepcopy(AGGREGATE), colorField="retailer", **REGION)
    assert _codes(findings) == [INVALID_PROP_VALUE] and "colorField" not in comp["layers"][0]
    comp, findings = _run(aggregate=copy.deepcopy(AGGREGATE), tooltipTemplate="{retailer}", **REGION)
    assert _codes(findings) == [INVALID_PROP_VALUE] and "tooltipTemplate" not in comp["layers"][0]


def test_aggregate_measure_named_like_a_reserved_name_dropped(map_parity):
    agg = copy.deepcopy(AGGREGATE)
    agg["measures"]["regionName"] = {"aggregate": "sum", "field": "stores"}
    agg["measures"]["state"] = {"aggregate": "sum", "field": "stores"}
    comp, findings = _run(aggregate=agg, **REGION)
    assert _codes(findings) == [INVALID_PROP_VALUE] * 2
    assert set(comp["layers"][0]["aggregate"]["measures"]) == {"stores", "tied_pct", "managers"}


def test_framing_insets_needs_region_only(map_parity):
    comp, findings = _run({"framing": "us-ca-insets"}, colorField="retailer", **REGION)
    assert not findings and comp["framing"] == "us-ca-insets"
    comp, findings = _run({"framing": "us-ca-insets"})
    assert _codes(findings) == [INVALID_PROP_VALUE] and "framing" not in comp
    comp, findings = _run({"framing": "us-ca-insets", "baseLayer": "osm"}, **REGION)
    assert _codes(findings) == [INVALID_PROP_VALUE] and "framing" not in comp
    comp, findings = _run({"framing": "mexico"})
    assert _codes(findings) == [INVALID_PROP_VALUE]


def test_attribution_needs_base_layer(map_parity):
    comp, findings = _run({"baseLayerAttribution": "© OSM"})
    assert _codes(findings) == [INVALID_PROP_VALUE] and "baseLayerAttribution" not in comp
    comp, findings = _run({"baseLayer": "osm", "baseLayerAttribution": "© OSM"})
    assert not findings
    for bad in ("<a>x</a>", "x" * 201, 4):
        comp, findings = _run({"baseLayer": "osm", "baseLayerAttribution": bad})
        assert _codes(findings) == [INVALID_PROP_VALUE], bad
    comp, findings = _run({"legendPlacement": "top"})
    assert _codes(findings) == [INVALID_PROP_VALUE] and "legendPlacement" not in comp
    comp, findings = _run({"legendPlacement": "side"})
    assert not findings
