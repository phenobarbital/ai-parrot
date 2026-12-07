"""FEAT-985 D11 — the closed ``map-parity`` / ``report-parity`` gates and their ``offered_schema`` strip."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.catalog import export, get_component  # noqa: F401
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

#: The gate set parrot-catalog 1.8.0 shipped; closed-path tests pin it (never the production state).
GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
_SPEC_DIR = Path(ix.__file__).resolve().parent / "spec"


@pytest.fixture
def gates(monkeypatch):
    """``gates(*extra)`` sets ENABLED_FEATURES to the 1.8.0 set plus ``extra``; clears the model cache."""

    def _set(*extra: str) -> None:
        clear_model_cache()
        monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | set(extra))

    yield _set
    monkeypatch.undo()
    clear_model_cache()


def _committed() -> dict:
    return json.loads((_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8"))


def test_constants_match_the_spec():
    assert ix.MAP_PARITY == "map-parity"
    assert ix.REPORT_PARITY == "report-parity"
    assert ix.MAP_PARITY_LAYER_PROPS == (
        "label", "categoryOrder", "neutralValues", "intensityField", "markerShape", "toggle", "visible", "aggregate",
    )
    assert ix.MAP_PARITY_MAP_PROPS == ("legendPlacement", "baseLayerAttribution", "framing")


def test_map_parity_requires_map_regions(gates, monkeypatch):
    gates(ix.MAP_PARITY)
    assert ix._gate_open(ix.MAP_PARITY) is True
    assert ix.render_instructions("⟦map-parity|x⟧") == "x"
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({ix.MAP_PARITY}))
    assert ix._gate_open(ix.MAP_PARITY) is False
    assert ix.render_instructions("⟦map-parity|x⟧") == ""


def _synthetic_map() -> dict:
    return {
        "properties": {"layers": {}, "legendPlacement": {}, "baseLayerAttribution": {}, "framing": {}},
        "$defs": {
            "MapLayer": {"properties": {"layer": {}, **{n: {} for n in ix.MAP_PARITY_LAYER_PROPS}}},
            "MapAggregateHue": {}, "MapAggregateMeasure": {}, "MapLayerAggregate": {}, "Other": {},
        },
    }


def test_synthetic_map_schema_stripped_while_closed(gates):
    gates()
    src = _synthetic_map()
    snapshot = copy.deepcopy(src)
    out = ix.offered_schema("Map", src)
    assert src == snapshot
    assert "layers" in out["properties"]
    assert not set(out["properties"]) & set(ix.MAP_PARITY_MAP_PROPS)
    assert set(out["$defs"]["MapLayer"]["properties"]) == {"layer"}
    assert set(out["$defs"]) == {"MapLayer", "Other"}
    gates(ix.MAP_PARITY)
    opened = ix.offered_schema("Map", src)
    assert set(ix.MAP_PARITY_MAP_PROPS) <= set(opened["properties"])
    assert set(ix.MAP_PARITY_LAYER_PROPS) <= set(opened["$defs"]["MapLayer"]["properties"])
    assert {"MapAggregateHue", "MapAggregateMeasure", "MapLayerAggregate"} <= set(opened["$defs"])


def test_point_labels_value_pct_gated(gates):
    schema = {"properties": {"pointLabels": {"anyOf": [
        {"type": "boolean"}, {"enum": ["last", "value-pct"], "type": "string"}, {"type": "null"}]}}}
    gates()
    out = ix.offered_schema("Chart", schema)
    assert out["properties"]["pointLabels"]["anyOf"][1] == {"const": "last", "type": "string"}
    gates(ix.REPORT_PARITY)
    out = ix.offered_schema("Chart", schema)
    assert out["properties"]["pointLabels"]["anyOf"][1]["enum"] == ["last", "value-pct"]


def test_synthetic_chart_props_stripped_while_closed(gates):
    schema = {"properties": {n: {} for n in (*ix._REPORT_PARITY_CHART_PROPS, "title")}}
    gates()
    closed = set(ix.offered_schema("Chart", schema)["properties"])
    assert "title" in closed and not closed & set(ix._REPORT_PARITY_CHART_PROPS)
    gates(ix.REPORT_PARITY)
    assert set(schema["properties"]) <= set(ix.offered_schema("Chart", schema)["properties"])


def _synthetic_table() -> dict:
    return {"properties": {
        "groupSort": {}, "totalRow": {}, "totalLabel": {}, "totalRows": {},
        "measures": {"items": {"properties": {"decimals": {}, "field": {}}}},
    }}


def test_synthetic_datatable_schema_stripped_while_closed(gates):
    src = _synthetic_table()
    gates()
    out = ix.offered_schema("DataTable", src)
    assert {"totalRows", "measures"} <= set(out["properties"])
    assert not set(out["properties"]) & set(ix._REPORT_PARITY_TABLE_PROPS)
    assert set(out["properties"]["measures"]["items"]["properties"]) == {"field"}
    gates(ix.REPORT_PARITY)
    opened = ix.offered_schema("DataTable", src)
    assert set(ix._REPORT_PARITY_TABLE_PROPS) <= set(opened["properties"])
    assert "decimals" in opened["properties"]["measures"]["items"]["properties"]


def test_closed_artifact_is_byte_identical():
    artifact, lock = export.render_artifact()
    assert artifact == (_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8")
    assert lock == (_SPEC_DIR / "version.lock").read_text(encoding="utf-8")
