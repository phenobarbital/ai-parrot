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
