"""FEAT-985 D11 — the closed ``map-parity`` / ``report-parity`` gates and their ``offered_schema`` strip."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.models.outputs import MapLayer, StructuredChartConfig, StructuredMapConfig
from parrot.outputs.a2ui.catalog import export, get_component
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

#: The gate set parrot-catalog 1.8.0 shipped; closed-path tests pin it (never the production state).
GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
#: The five gates parrot-catalog 1.9.0 opens in one export; the committed artifact is rendered with them open.
RELEASE_1_9_0 = ("map-parity", "report-parity", "dashboard-parity", "thermometer-targets", "category-tiles")
# 1.10.0 (FEAT-1095) opens the five section-card gates; the committed artifact is this release's render.
RELEASE_1_10_0 = RELEASE_1_9_0 + ("section-cards", "head-icon", "head-meta", "ledger-share-total", "split-click")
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


_LAYER_PROPS = set(ix.MAP_PARITY_LAYER_PROPS)
_MAP_PROPS = set(ix.MAP_PARITY_MAP_PROPS)
_CHART_PROPS = {"categoryOrder", "neutralValues", "legendPosition", "seriesDomain"}
_AGG_DEFS = ("MapAggregateHue", "MapAggregateMeasure", "MapLayerAggregate")


def _offered(name: str) -> dict:
    return ix.offered_schema(name, get_component(name).definition.schema_)


def _committed_entry(name: str) -> dict:
    entry = dict(_committed()["components"][name])
    entry.pop("allowedParents", None)
    entry.pop("allowedChildren", None)
    return entry


def test_fields_by_alias_and_name():
    from pydantic import ValidationError

    by_alias = MapLayer.model_validate(
        {"layer": "x", "columns": [], "categoryOrder": ["a"], "neutralValues": ["b"], "intensityField": "i", "markerShape": "flag",
         "label": "L", "toggle": True, "visible": False,
         "aggregate": {"hue": {"field": "f"}, "measures": {"m": {"aggregate": "sum", "field": "v"}}}}
    )
    by_name = MapLayer(layer="x", columns=[], category_order=["a"], neutral_values=["b"], intensity_field="i", marker_shape="flag")
    assert by_alias.category_order == by_name.category_order == ["a"]
    assert by_alias.aggregate.measures["m"].aggregate == "sum"
    assert StructuredMapConfig.model_validate({"layers": [], "legendPlacement": "side",
                                               "baseLayerAttribution": "x", "framing": "geo"}).legend_placement == "side"
    assert StructuredMapConfig(layers=[], legend_placement="overlay", base_layer_attribution="x", framing="us-ca-insets")
    chart = StructuredChartConfig.model_validate(
        {"type": "bar", "x": "a", "y": ["b"], "legendPosition": "right", "seriesDomain": "w", "categoryOrder": ["a"], "neutralValues": ["n"],
         "pointLabels": "value-pct"}
    )
    assert chart.legend_position == "right" and chart.series_domain == "w"
    assert StructuredChartConfig(type="bar", x="a", y=["b"], legend_position="bottom", series_domain="w").legend_position == "bottom"
    with pytest.raises(ValidationError):
        MapLayer.model_validate({"layer": "x", "columns": [], "markerShape": "pin"})
    with pytest.raises(ValidationError):
        StructuredMapConfig.model_validate({"layers": [], "framing": "mexico"})
    with pytest.raises(ValidationError):
        StructuredChartConfig.model_validate({"type": "bar", "x": "a", "y": ["b"], "legendPosition": "top"})
    with pytest.raises(ValidationError):
        MapLayer.model_validate({"layer": "x", "columns": [], "categoryOrder": [str(i) for i in range(65)]})


def test_map_parity_closed_strips_props(gates):
    gates()
    out = _offered("Map")
    assert not set(out["properties"]) & _MAP_PROPS
    assert not _LAYER_PROPS & set(out["$defs"]["MapLayer"]["properties"])
    assert not set(_AGG_DEFS) & set(out["$defs"])
    gates(*RELEASE_1_10_0)  # the committed 1.10.0 artifact is the all-open schema
    assert _offered("Map") == _committed_entry("Map")


def test_map_parity_open_offers_props(gates):
    gates(ix.MAP_PARITY)
    out = _offered("Map")
    assert _MAP_PROPS <= set(out["properties"])
    assert _LAYER_PROPS <= set(out["$defs"]["MapLayer"]["properties"])
    assert set(_AGG_DEFS) <= set(out["$defs"])
    assert out["properties"]["framing"]["anyOf"][0]["enum"] == ["geo", "us-ca-insets"]


def test_report_parity_chart_real_schema(gates):
    gates()
    out = _offered("Chart")
    assert not set(out["properties"]) & _CHART_PROPS
    assert "value-pct" not in json.dumps(out["properties"]["pointLabels"])
    gates(*RELEASE_1_10_0)
    assert _offered("Chart") == _committed_entry("Chart")
    assert _offered("Chart")["properties"]["pointLabels"] == _committed()["components"]["Chart"]["properties"]["pointLabels"]
    gates(ix.REPORT_PARITY)
    out = _offered("Chart")
    assert _CHART_PROPS <= set(out["properties"])
    assert "value-pct" in json.dumps(out["properties"]["pointLabels"])


def test_no_colour_valued_prop_added(gates):
    gates(ix.MAP_PARITY, ix.REPORT_PARITY)
    map_schema, chart_schema = _offered("Map"), _offered("Chart")
    layer_props = map_schema["$defs"]["MapLayer"]["properties"]
    checked = [map_schema["properties"][n] for n in _MAP_PROPS]
    checked += [layer_props[n] for n in _LAYER_PROPS]
    checked += [chart_schema["properties"][n] for n in _CHART_PROPS]
    checked += [map_schema["$defs"][n] for n in _AGG_DEFS]
    for schema in checked:
        text = json.dumps(schema)
        assert '"format": "color"' not in text
        assert "#" not in json.dumps(schema.get("pattern", ""))
    names = _MAP_PROPS | _LAYER_PROPS | _CHART_PROPS
    assert not any(n.endswith(("Color", "Colors")) for n in names)
    assert "categoryColors" not in json.dumps(map_schema) + json.dumps(chart_schema)


def test_report_parity_datatable_real_schema(gates):
    gates()
    out = _offered("DataTable")
    assert not set(out["properties"]) & {"groupSort", "totalRow", "totalLabel"}
    assert "totalRows" in out["properties"]
    assert "decimals" not in out["properties"]["measures"]["items"]["properties"]
    gates(*RELEASE_1_10_0)
    assert _offered("DataTable") == _committed_entry("DataTable")
    gates(ix.REPORT_PARITY)
    out = _offered("DataTable")
    props = out["properties"]
    assert {"groupSort", "totalRow", "totalLabel", "totalRows"} <= set(props)
    assert props["groupSort"]["properties"]["dir"]["enum"] == ["asc", "desc"]
    assert props["totalLabel"]["maxLength"] == 40
    decimals = props["measures"]["items"]["properties"]["decimals"]
    assert (decimals["minimum"], decimals["maximum"]) == (0, 4)
