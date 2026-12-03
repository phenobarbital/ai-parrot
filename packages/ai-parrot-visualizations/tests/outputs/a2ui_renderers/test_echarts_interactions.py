"""FEAT-950 TASK-5973: interactive surfaces render through every static lane without ``BakeError``."""

from __future__ import annotations

import importlib

import pytest

pytest.importorskip("jsonpointer")

from parrot.outputs.a2ui.models import Component, CreateSurface

pytestmark = pytest.mark.asyncio

_CLICK = {
    "functionCall": {"call": "setFilter", "args": {"column": "month", "values": [{"path": "/$event/category"}]}}
}
_ROWS = [{"month": "Jan", "rev": 10}, {"month": "Feb", "rev": 20}]

# (module, class, extra module the lane needs at render time or None)
_LANES = [
    ("echarts", "EChartsRenderer", None),
    ("folium_map", "FoliumMapRenderer", "folium"),
    ("pdf", "PDFRenderer", "weasyprint"),
    ("adaptive_cards", "AdaptiveCardsRenderer", None),
    ("interactive_html", "InteractiveHTMLRenderer", None),
    ("ssr_html", "SSRHTMLRenderer", None),
]


def _surface(*components: Component) -> CreateSurface:
    return CreateSurface(
        surfaceId="main",
        catalogId="https://parrot.dev/catalogs/v1",
        components=list(components),
        dataModel={"rows": _ROWS, "points": [{"lat": 40.4, "lon": -3.7, "name": "Madrid"}]},
    )


def _chart() -> Component:
    return Component(
        id="chart",
        component="Chart",
        type="bar",
        x="month",
        y=["rev"],
        data={"path": "/rows"},
        interactions={"pointClick": _CLICK, "blankClick": {"functionCall": {"call": "clear"}}},
    )


def _map() -> Component:
    return Component(
        id="map",
        component="Map",
        title="Stores",
        viewport={"center": [40.4, -3.7], "zoom": 6},
        data={"path": "/points"},
        interactions={"blankClick": {"functionCall": {"call": "clear"}}},
    )


def _e1(with_map: bool = False) -> CreateSurface:
    """Chart + DataTable (+ Map for the folium lane), each declaring interactions bound to ``/$event``."""
    table = Component(
        id="table",
        component="DataTable",
        columns=[{"key": "month", "label": "Month"}, {"key": "rev", "label": "Rev"}],
        data={"path": "/rows"},
        interactions={"rowClick": _CLICK},
    )
    return _surface(_chart(), table, *([_map()] if with_map else []))


def _e5(with_map: bool = False) -> CreateSurface:
    """A KPICard carrying ``aggregate`` and ``kpiClick`` next to the chart and map."""
    kpi = Component(
        id="kpi",
        component="KPICard",
        title="Revenue",
        value=30,
        aggregate={"column": "rev", "op": "sum"},
        interactions={"kpiClick": _CLICK},
    )
    return _surface(kpi, _chart(), *([_map()] if with_map else []))


@pytest.mark.parametrize(
    "module, cls, needs, make",
    [(*lane, make) for lane in _LANES for make in (_e1, _e5)],
    ids=[f"{lane[0]}-{name}" for lane in _LANES for name in ("E1", "E5")],
)
async def test_interactive_surface_renders_without_bake_error(module: str, cls: str, needs: str | None, make):
    if needs:
        pytest.importorskip(needs)
    renderer_cls = getattr(importlib.import_module(f"parrot.outputs.a2ui_renderers.{module}"), cls)
    artifact = await renderer_cls().render(make(with_map=module == "folium_map"))
    assert artifact.content
