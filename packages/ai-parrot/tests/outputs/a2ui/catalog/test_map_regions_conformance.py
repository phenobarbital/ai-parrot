"""FEAT-982 D3/D4 — Map region-prop conformance, gate closed and open."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import _check_map_layers
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

COLUMNS = [
    {"name": "state", "type": "string"},
    {"name": "region", "type": "string"},
    {"name": "claims", "type": "integer"},
]
REGION = {"regions": "us-states", "regionField": "state", "dataShape": "rows"}


@pytest.fixture
def map_regions(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MAP_REGIONS})


def _run(**layer):
    comp = {"id": "m", "component": "Map", "layers": [{"layer": "l", "columns": COLUMNS, **layer}]}
    findings: list = []
    _check_map_layers(comp, findings)
    return comp["layers"][0], findings


def test_closed_gate_drops_all_four_as_unknown_prop(gates_1_7_0):
    layer, findings = _run(**REGION, valueField="claims", colorScale="heat")
    assert not set(ix.MAP_REGION_PROPS) & set(layer)
    assert [f["code"] for f in findings] == [UNKNOWN_PROP] * 4
    assert {f["prop"] for f in findings} == {f"layers.0.{k}" for k in ix.MAP_REGION_PROPS}
    assert all(f["action"] == "dropped" for f in findings)


def test_open_gate_keeps_a_valid_layer(map_regions):
    layer, findings = _run(**REGION, valueField="claims", colorScale="heat")
    assert findings == []
    assert set(ix.MAP_REGION_PROPS) <= set(layer)


def test_open_gate_binding_values_are_not_judged(map_regions):
    layer, findings = _run(**{**REGION, "regionField": {"path": "/rf"}}, valueField={"path": "/vf"})
    assert findings == []
    assert layer["valueField"] == {"path": "/vf"}


def test_open_gate_categorical_fill_is_kept(map_regions):
    layer, findings = _run(**REGION, colorField="region")
    assert findings == [] and layer["colorField"] == "region"


@pytest.mark.parametrize(
    "extra,dropped,survivors",
    [
        ({"regionField": "nope"}, "regions", set()),
        ({"dataShape": "geojson"}, "regions", set()),
        ({"regionField": None}, "regions", set()),
        ({"valueField": "region"}, "valueField", {"regions", "regionField"}),
        ({"valueField": "claims", "colorField": "region"}, "colorField", {"regions", "valueField"}),
        ({"sizeField": "claims"}, "sizeField", {"regions", "regionField"}),
        ({"colorScale": "viridis"}, "colorScale", {"regions", "regionField"}),
    ],
)
def test_open_gate_rules_one_finding_each(map_regions, extra, dropped, survivors):
    spec = {**REGION, **extra}
    spec = {k: v for k, v in spec.items() if v is not None}
    layer, findings = _run(**spec)
    assert len(findings) == 1, findings
    assert findings[0]["code"] == INVALID_PROP_VALUE
    assert findings[0]["prop"] == f"layers.0.{dropped}"
    assert dropped not in layer
    assert survivors <= set(layer)
    if dropped == "regions":
        assert not set(ix.MAP_REGION_PROPS) & set(layer)


def test_open_gate_region_field_without_regions(map_regions):
    layer, findings = _run(regionField="state")
    assert [f["prop"] for f in findings] == ["layers.0.regionField"]
    assert "regionField" not in layer


def test_missing_column_reported_once_by_the_old_rule(map_regions):
    layer, findings = _run(**REGION, colorField="ghost")
    assert [f["prop"] for f in findings] == ["layers.0.colorField"]


@pytest.mark.parametrize("bad", ["mx-states", 42, ["us-states"]])
def test_open_gate_unsupported_region_kind_is_dropped(map_regions, bad):
    layer, findings = _run(**{**REGION, "regions": bad})
    assert not set(ix.MAP_REGION_PROPS) & set(layer)
    assert [f["code"] for f in findings] == [INVALID_PROP_VALUE]
    assert findings[0]["prop"] == "layers.0.regions"
