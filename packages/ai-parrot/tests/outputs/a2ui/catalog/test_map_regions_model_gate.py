"""FEAT-982 — MapLayer region fields and the closed ``map-regions`` gate."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from pydantic import ValidationError

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.models.outputs import MapLayer
from parrot.outputs.a2ui.catalog import export, get_component
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

COLUMNS = [
    {"name": "state", "type": "string", "title": "State"},
    {"name": "claims", "type": "integer", "title": "Claims"},
]
_SPEC_DIR = Path(export.__file__).parent / "parrot" / "spec"


@pytest.fixture
def map_regions(monkeypatch):
    """Open ``map-regions`` for one test on top of the enabled set."""
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MAP_REGIONS})
    yield
    monkeypatch.undo()
    clear_model_cache()


def _source_schema() -> dict:
    return get_component("Map").definition.schema_


def _layer_props() -> dict:
    return ix.offered_schema("Map", _source_schema())["$defs"]["MapLayer"]["properties"]


def test_fields_by_alias_and_name():
    by_alias = MapLayer(
        layer="l",
        columns=COLUMNS,
        dataShape="rows",
        regions="us-states",
        regionField="state",
        valueField="claims",
        colorScale="heat",
    )
    by_name = MapLayer(
        layer="l",
        columns=COLUMNS,
        data_shape="rows",
        regions="us-states",
        region_field="state",
        value_field="claims",
        color_scale="heat",
    )
    for layer in (by_alias, by_name):
        assert (layer.regions, layer.region_field, layer.value_field, layer.color_scale) == (
            "us-states",
            "state",
            "claims",
            "heat",
        )
    assert by_alias.model_dump(by_alias=True) == by_name.model_dump(by_alias=True)
    bare = MapLayer(layer="l", columns=COLUMNS)
    assert bare.regions is None and bare.color_scale is None


@pytest.mark.parametrize("field,value", [("regions", "mx-states"), ("colorScale", "viridis")])
def test_enums_reject_unknown(field, value):
    with pytest.raises(ValidationError) as err:
        MapLayer(layer="l", columns=COLUMNS, **{field: value})
    assert [e["loc"] for e in err.value.errors()] == [(field,)]


def test_gate_closed_by_default_and_strips_props(gates_1_7_0):
    assert ix.MAP_REGIONS not in ix.ENABLED_FEATURES
    props = _layer_props()
    assert not set(ix.MAP_REGION_PROPS) & set(props)
    assert {"sizeField", "colorField"} <= set(props)


def test_gate_open_offers_props(map_regions):
    props = _layer_props()
    assert set(ix.MAP_REGION_PROPS) <= set(props)
    scale = props["colorScale"]
    enum = scale.get("enum") or next(o["enum"] for o in scale["anyOf"] if "enum" in o)
    assert enum == ["blues", "heat"]


def test_offered_schema_never_mutates_source():
    before = copy.deepcopy(_source_schema())
    ix.offered_schema("Map", _source_schema())
    assert _source_schema() == before
    assert set(ix.MAP_REGION_PROPS) <= set(_source_schema()["$defs"]["MapLayer"]["properties"])


def test_closed_gate_artifact_is_unchanged():
    artifact, lock = export.render_artifact()
    assert artifact == (_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8")
    assert lock == (_SPEC_DIR / "version.lock").read_text(encoding="utf-8")
    # 1.8.0 opened map-regions: the production render (which this test compares) now carries the region props.
    assert ix.MAP_REGIONS in ix.ENABLED_FEATURES and '"regionField"' in artifact
