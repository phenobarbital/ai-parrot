"""FEAT-977 TASK-6148: Map layer ``sizeField`` / ``colorField``."""

from __future__ import annotations

import json
from pathlib import Path

from parrot.models.outputs import MapLayer
from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import _check_map_layers, strip_unknown_props
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.catalog.parrot.map import MAP_INSTRUCTIONS, _layer_summary_text
from parrot.outputs.a2ui.models import Component, CreateSurface

ARTIFACT = Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"
COLUMNS = [
    {"name": "state", "type": "string"},
    {"name": "region", "type": "string"},
    {"name": "headcount", "type": "integer"},
    {"name": "ratio", "type": "number"},
]


def _comp(**layer):
    return {"id": "m", "component": "Map", "layers": [{"layer": "l", "columns": COLUMNS, **layer}]}


def _run(**layer):
    comp = _comp(**layer)
    findings: list = []
    _check_map_layers(comp, findings)
    return comp["layers"][0], findings


def test_artifact_has_the_layer_fields():
    text = ARTIFACT.read_text(encoding="utf-8")
    assert '"sizeField"' in text and '"colorField"' in text
    layer = json.loads(text)
    assert "MapLayer" in json.dumps(layer)


def test_model_aliases_and_defaults():
    layer = MapLayer.model_validate({"layer": "l", "columns": [], "sizeField": "n", "colorField": "r"})
    assert layer.size_field == "n" and layer.color_field == "r"
    plain = MapLayer.model_validate({"layer": "l", "columns": []})
    assert plain.size_field is None and plain.color_field is None


def test_valid_fields_kept():
    layer, findings = _run(sizeField="headcount", colorField="region")
    assert findings == [] and layer["sizeField"] == "headcount" and layer["colorField"] == "region"
    assert _run(sizeField="ratio")[1] == []


def test_dangling_fields_dropped():
    layer, findings = _run(sizeField="nope", colorField="nada")
    assert "sizeField" not in layer and "colorField" not in layer
    assert [f["prop"] for f in findings] == ["layers.0.sizeField", "layers.0.colorField"]
    assert {f["code"] for f in findings} == {"INVALID_PROP_VALUE"} and findings[0]["action"] == "dropped"


def test_non_numeric_size_field_dropped():
    layer, findings = _run(sizeField="region")
    assert "sizeField" not in layer and len(findings) == 1


def test_non_numeric_colour_field_allowed():
    assert _run(colorField="headcount")[1] == []


def test_dispatched_from_strip_unknown_props():
    comp = Component.model_validate(_comp(sizeField="nope"))
    _, warnings = strip_unknown_props([comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert "INVALID_PROP_VALUE" in [w["code"] for w in warnings]


def test_summary_and_instructions_name_the_fields():
    text = _layer_summary_text({"layer": "l", "sizeField": "headcount", "colorField": "region"})
    assert "size=headcount" in text and "colour=region" in text
    assert "sizeField" in MAP_INSTRUCTIONS and "colorField" in MAP_INSTRUCTIONS


def test_fixture_validates_and_is_fixture_only():
    example = EXAMPLES["map_bubbles"]
    assert example["guide"] is False and example["requires"] == frozenset()
    envelope = CreateSurface.model_validate(example["surface"]["createSurface"])
    validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")
