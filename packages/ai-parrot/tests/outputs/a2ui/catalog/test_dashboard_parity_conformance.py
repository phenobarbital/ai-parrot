"""FEAT-985 D12-D17 conformance — closed: UNKNOWN_PROP; open: one INVALID_PROP_VALUE per drop."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, INVALID_PROP_VALUE, UNKNOWN_PROP, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.models import Component

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
ALL_OPEN = GATES_1_8_0 | {ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY}


@pytest.fixture
def dashboard(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ALL_OPEN)
    yield
    monkeypatch.undo()
    clear_model_cache()


@pytest.fixture
def closed(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0)
    yield
    monkeypatch.undo()
    clear_model_cache()


def _strip(component: str, **props):
    cleaned, warnings = strip_unknown_props(
        [{"id": "c", "component": component, **props}], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )
    return cleaned[0], warnings


def _codes(warnings) -> list[str]:
    return sorted(w["code"] for w in warnings)


BAR = {"type": "bar", "x": "status", "y": ["stores"], "data": {"path": "/d"}}
DONUT = {"type": "donut", "x": "status", "y": ["stores"], "data": {"path": "/d"}}
KPI = {"label": "Stores", "value": 3}


def test_chart_tone_single_series_only(dashboard):
    comp, warnings = _strip("Chart", **BAR, tone="positive")
    assert not warnings and comp["tone"] == "positive"
    for chart in (
        {**DONUT, "tone": "positive"},
        {**BAR, "colorBy": "category", "tone": "positive"},
        {**BAR, "variant": "split", "tone": "positive"},
        {**BAR, "y": ["a", "b"], "tone": "positive"},
    ):
        comp, warnings = _strip("Chart", **chart)
        assert _codes(warnings) == [INVALID_PROP_VALUE] and "tone" not in comp, chart
    comp, warnings = _strip("Chart", **BAR, tone="#ff0000")
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "tone" not in comp


def test_legend_values_pie_only(dashboard):
    comp, warnings = _strip("Chart", **DONUT, legendValues="value-pct")
    assert not warnings and comp["legendValues"] == "value-pct"
    comp, warnings = _strip("Chart", **BAR, legendValues="pct")
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "legendValues" not in comp


def test_sparkline_needs_series(dashboard):
    comp, warnings = _strip("KPICard", **KPI, series=[1, 2, 3], sparkline="line")
    assert not warnings and comp["sparkline"] == "line"
    comp, warnings = _strip("KPICard", **KPI, sparkline="line")
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "sparkline" not in comp


def test_closed_gate_unknown_props(closed):
    comp, warnings = _strip("KPICard", **KPI, series=[1, 2], sparkline="bars")
    assert _codes(warnings) == [UNKNOWN_PROP] and "sparkline" not in comp
    comp, warnings = _strip("Chart", **DONUT, tone="positive", legendValues="pct")
    assert _codes(warnings) == [UNKNOWN_PROP] * 2
    assert "tone" not in comp and "legendValues" not in comp
    comp, warnings = _strip("KPICard", **KPI, tone="good")  # the existing KPICard.tone is untouched
    assert not warnings and comp["tone"] == "good"


def _overlay_chart(**args):
    action = {"functionCall": {"call": "openOverlay", "args": {"contentId": "o1", **args}}}
    return [
        Component.model_validate({"id": "ch", "component": "Chart", **BAR, "interactions": {"pointClick": action}}),
        Component.model_validate({"id": "o1", "component": "Column", "children": []}),
    ]


def test_overlay_subtitle_size_closed_is_soft(closed):
    comps = _overlay_chart(subtitle="Sub", size="wide")
    issues = validate_components(comps, origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID,
                                 props_mode="report")
    assert [i for i in issues if i["severity"] == "hard"] == []
    cleaned, warnings = strip_unknown_props(
        [c.model_dump(by_alias=True, exclude_none=True) for c in comps],
        origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID,
    )
    assert _codes(warnings) == [UNKNOWN_PROP] * 2
    args = cleaned[0]["interactions"]["pointClick"]["functionCall"]["args"]
    assert "subtitle" not in args and "size" not in args


def test_overlay_subtitle_size_open(dashboard):
    issues = validate_components(_overlay_chart(subtitle="Sub", size="wide"), origin=ProducerOrigin.LLM,
                                 surface_catalog_id=DEFAULT_CATALOG_ID, props_mode="report")
    assert [i for i in issues if i["severity"] == "hard"] == []
    issues = validate_components(_overlay_chart(size="huge"), origin=ProducerOrigin.LLM,
                                 surface_catalog_id=DEFAULT_CATALOG_ID, props_mode="report")
    assert [i["code"] for i in issues if i["severity"] == "hard"] == ["INVALID_REACTION_ARGS"]


COLS = [{"name": "region", "title": "Region"}, {"name": "month", "title": "Month"}, {"name": "stores", "title": "S"}]
PIVOT = {"columns": COLS, "data": {"path": "/t"}, "variant": "pivot"}


def test_pivot_measures_exclusive(dashboard):
    measures = [{"field": "stores", "label": "Stores"}]
    comp, warnings = _strip("DataTable", **PIVOT, pivot={"column": "month", "measures": measures})
    assert not warnings
    comp, warnings = _strip("DataTable", **PIVOT, pivot={"column": "month", "rows": "region", "measure": "stores",
                                                         "measures": measures})
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "measures" not in comp["pivot"]
    comp, warnings = _strip("DataTable", **PIVOT, pivot={"column": "month", "measures": measures * 7})
    # the dropped prop leaves a pivot nothing can render: one extra `kept` finding (spec D14)
    assert _codes(warnings) == [INVALID_PROP_VALUE] * 2 and "measures" not in comp["pivot"]
    assert [w["action"] for w in warnings] == ["dropped", "kept"]
    comp, warnings = _strip("DataTable", **PIVOT, pivot={"column": "month", "measures": measures, "sort": "total",
                                                         "mutedRows": ["2025"]})
    assert _codes(warnings) == [INVALID_PROP_VALUE] * 2
    comp, warnings = _strip("DataTable", **PIVOT, pivot={"column": "month", "measures": [{"field": "nope", "label": "x"}]})
    assert _codes(warnings) == [INVALID_PROP_VALUE] * 2
    comp, warnings = _strip("DataTable", **PIVOT, pivot={"column": "month", "measures": measures,
                                                         "delta": {"label": "x" * 41}})
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "delta" not in comp["pivot"]


def test_pivot_totals_gated_by_variant(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | {ix.MAP_PARITY, ix.REPORT_PARITY})
    grouped = {"columns": COLS, "data": {"path": "/t"}, "variant": "grouped", "groupBy": ["region"],
               "measures": [{"field": "stores", "aggregate": "sum"}], "totalRow": True}
    comp, warnings = _strip("DataTable", **grouped)
    assert not warnings
    pivot = {**PIVOT, "pivot": {"column": "month", "rows": "region", "measure": "stores"}, "totalRow": True}
    comp, warnings = _strip("DataTable", **pivot)
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "totalRow" not in comp
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ALL_OPEN)
    comp, warnings = _strip("DataTable", **pivot)
    assert not warnings and comp["totalRow"] is True
    comp, warnings = _strip("DataTable", **pivot, totalColumn=False)
    assert not warnings
    comp, warnings = _strip("DataTable", **grouped, totalColumn=True)
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "totalColumn" not in comp
    clear_model_cache()


def _table(**props):
    return [Component.model_validate({"id": "t", "component": "DataTable", "columns": COLS, "data": {"path": "/t"},
                                      "interactions": {"rowClick": {"functionCall": {"call": "setFilter", "args": {
                                          "column": "region", "values": [{"path": "/$event/key"}]}}}}, **props})]


def _hard(comps):
    issues = validate_components(comps, origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID,
                                 props_mode="report")
    return [i["code"] for i in issues if i["severity"] == "hard"]


def test_pivot_rowclick_payload(dashboard, monkeypatch):
    keyed = {"variant": "pivot", "pivot": {"column": "month", "rows": "region", "measure": "stores"}}
    assert "EVENT_NOT_EMITTED_BY_VARIANT" not in _hard(_table(**keyed))
    with_measures = {"variant": "pivot", "pivot": {"column": "month", "measures": [{"field": "stores", "label": "S"}]}}
    assert "EVENT_NOT_EMITTED_BY_VARIANT" in _hard(_table(**with_measures))
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0)
    assert "EVENT_NOT_EMITTED_BY_VARIANT" in _hard(_table(**keyed))


def test_compare_variant_shape(dashboard):
    cmp = {"key": "region", "column": "month", "measures": [{"field": "stores", "label": "Stores"}]}
    comp, warnings = _strip("DataTable", **{"columns": COLS, "data": {"path": "/t"}, "variant": "compare",
                                            "compare": cmp})
    assert not warnings
    comp, warnings = _strip("DataTable", **{"columns": COLS, "data": {"path": "/t"}, "variant": "compare"})
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "variant" not in comp
    comp, warnings = _strip("DataTable", **{"columns": COLS, "data": {"path": "/t"}, "compare": cmp})
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "compare" not in comp
    for bad in ({**cmp, "key": "nope"}, {**cmp, "sort": "x"}, {**cmp, "defaultA": 3},
                {**cmp, "measures": [{"field": "stores", "label": "x" * 41}]}):
        comp, warnings = _strip("DataTable", **{"columns": COLS, "data": {"path": "/t"}, "variant": "compare",
                                                "compare": bad})
        assert INVALID_PROP_VALUE in _codes(warnings) and "compare" not in comp, bad


def test_closed_pivot_v2_unknown(closed):
    pivot = {"column": "month", "rows": "region", "measure": "stores", "measures": [{"field": "stores", "label": "S"}],
             "delta": {"label": "d"}}
    comp, warnings = _strip("DataTable", **PIVOT, pivot=pivot)
    assert _codes(warnings).count(UNKNOWN_PROP) >= 2
    assert "measures" not in comp["pivot"] and "delta" not in comp["pivot"]


# --- D15: Map tone / splitFields / us-insets --------------------------------------------------------------------
from parrot.outputs.a2ui.catalog._conformance import _check_map_layers  # noqa: E402

MAP_ROWS = [
    {"name": "state", "type": "string"}, {"name": "retailer", "type": "string"}, {"name": "lat", "type": "number"},
    {"name": "stores", "type": "integer"}, {"name": "covered", "type": "integer"}, {"name": "uncovered", "type": "number"},
]
US = {"regions": "us-states", "regionField": "state", "dataShape": "rows"}


def _map(map_props: dict | None = None, **layer):
    comp = {"id": "m", "component": "Map", "layers": [{"layer": "l", "columns": MAP_ROWS, **layer}],
            **(map_props or {})}
    findings: list = []
    _check_map_layers(comp, findings)
    return comp, findings


SPLIT = {"splitFields": [{"field": "covered", "label": "Covered"}, {"field": "uncovered", "label": "Uncovered"}],
         "splitDomain": "status"}


def test_map_tone_rules(dashboard):
    comp, findings = _map(tone="positive", **US)
    assert not findings and comp["layers"][0]["tone"] == "positive"
    comp, findings = _map(tone="positive")  # point layer
    assert _codes(findings) == [INVALID_PROP_VALUE] and "tone" not in comp["layers"][0]
    comp, findings = _map(tone="positive", colorField="retailer", **US)
    assert _codes(findings) == [INVALID_PROP_VALUE]
    comp, findings = _map(tone="positive", valueField="stores", **US)
    assert not findings
    comp, findings = _map(tone="positive", intensityField="stores", valueField="stores", **US)
    assert "tone" in comp["layers"][0]
    comp, findings = _map(tone="red", **US)
    assert _codes(findings) == [INVALID_PROP_VALUE]


def test_split_fields_rules(dashboard):
    comp, findings = _map({"framing": "us-insets"}, **US, **SPLIT)
    assert not findings and "splitFields" in comp["layers"][0]
    comp, findings = _map(**US, **SPLIT)  # no insets framing
    assert _codes(findings) == [INVALID_PROP_VALUE]
    assert "splitFields" not in comp["layers"][0] and "splitDomain" not in comp["layers"][0]
    comp, findings = _map({"framing": "us-insets"}, **US, splitFields=SPLIT["splitFields"])  # no domain
    assert _codes(findings) == [INVALID_PROP_VALUE] and "splitFields" not in comp["layers"][0]
    comp, findings = _map({"framing": "us-insets"}, **US, splitDomain="status")
    assert _codes(findings) == [INVALID_PROP_VALUE] and "splitDomain" not in comp["layers"][0]
    for extra in ({"colorField": "retailer"}, {"valueField": "stores"}, {"tone": "primary"}):
        comp, findings = _map({"framing": "us-insets"}, **US, **SPLIT, **extra)
        assert "splitFields" not in comp["layers"][0], extra
        assert _codes(findings) == [INVALID_PROP_VALUE], extra
    one = {"splitFields": SPLIT["splitFields"][:1], "splitDomain": "status"}
    comp, findings = _map({"framing": "us-insets"}, **US, **one)
    assert _codes(findings) == [INVALID_PROP_VALUE]
    dup = {"splitFields": [{"field": "covered", "label": "A"}, {"field": "uncovered", "label": "A"}],
           "splitDomain": "status"}
    comp, findings = _map({"framing": "us-insets"}, **US, **dup)
    assert _codes(findings) == [INVALID_PROP_VALUE]
    text = {"splitFields": [{"field": "retailer", "label": "A"}, {"field": "uncovered", "label": "B"}],
            "splitDomain": "status"}
    comp, findings = _map({"framing": "us-insets"}, **US, **text)
    assert _codes(findings) == [INVALID_PROP_VALUE]
    comp, findings = _map({"framing": "us-insets"}, categoryOrder=["a"], **US, **SPLIT)
    assert not findings and comp["layers"][0]["categoryOrder"] == ["a"]


def test_us_insets_requires_us_states(dashboard):
    comp, findings = _map({"framing": "us-insets"}, **{**US, "regions": "ca-provinces"})
    assert _codes(findings) == [INVALID_PROP_VALUE] and "framing" not in comp
    comp, findings = _map({"framing": "us-insets"}, **US)
    assert not findings and comp["framing"] == "us-insets"
    comp, findings = _map({"framing": "us-insets", "baseLayer": "osm"}, **US)
    assert _codes(findings) == [INVALID_PROP_VALUE]


def test_region_label_field_insets_only(dashboard):
    comp, findings = _map(labelField="state", **US)
    assert _codes(findings) == [INVALID_PROP_VALUE] and "labelField" not in comp["layers"][0]
    comp, findings = _map({"framing": "us-insets"}, labelField="state", **US)
    assert not findings and comp["layers"][0]["labelField"] == "state"
    comp, findings = _map(labelField="retailer")  # marker layer
    assert not findings


def test_closed_dashboard_map_props(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | {ix.MAP_PARITY, ix.REPORT_PARITY})
    comp, findings = _map({"framing": "us-ca-insets"}, tone="primary", **US, **SPLIT)
    assert _codes(findings) == [UNKNOWN_PROP] * 3
    layer = comp["layers"][0]
    assert not {"tone", "splitFields", "splitDomain"} & set(layer)
    comp, findings = _map({"framing": "us-insets"}, **US)
    assert _codes(findings) == [INVALID_PROP_VALUE] and "framing" not in comp
    comp, findings = _map(labelField="state", **US)  # today's behaviour: no drop
    assert not findings


def test_intensity_dropped_when_tone_dropped(dashboard):
    comp, findings = _map(tone="red", intensityField="stores", **US)
    layer = comp["layers"][0]
    assert "tone" not in layer and "intensityField" not in layer
    assert _codes(findings) == [INVALID_PROP_VALUE] * 2
