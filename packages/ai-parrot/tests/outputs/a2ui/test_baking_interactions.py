"""FEAT-950 TASK-5973: static lanes strip ``interactions``; the overlay boundary is characterized."""

from __future__ import annotations

import pytest

pytest.importorskip("jsonpointer")

from parrot.outputs.a2ui.baking import BakeError, bake_envelope
from parrot.outputs.a2ui.models import Component, CreateSurface

_CLICK = {
    "functionCall": {"call": "setFilter", "args": {"column": "state", "values": [{"path": "/$event/category"}]}}
}
_ROWS = [{"state": "TX", "headcount": 120}, {"state": "CA", "headcount": 95}]


def _surface(*components: Component, data_model: dict) -> CreateSurface:
    return CreateSurface(
        surfaceId="main",
        catalogId="https://parrot.dev/catalogs/v1",
        components=list(components),
        dataModel=data_model,
    )


def _e1() -> CreateSurface:
    return _surface(
        Component(
            id="chart",
            component="Chart",
            chartType="bar",
            data={"path": "/rows"},
            interactions={"pointClick": _CLICK, "blankClick": {"functionCall": {"call": "clear"}}},
        ),
        Component(id="table", component="DataTable", data={"path": "/rows"}),
        data_model={"rows": _ROWS},
    )


def _e5() -> CreateSurface:
    return _surface(
        Component(
            id="kpi",
            component="KPICard",
            title="Headcount",
            value=215,
            aggregate={"column": "headcount", "op": "sum"},
            interactions={"kpiClick": _CLICK},
        ),
        data_model={"rows": _ROWS},
    )


def test_bake_drops_interactions():
    baked = bake_envelope(_e1())
    assert {c["id"] for c in baked} >= {"chart", "table"}
    assert all("interactions" not in c for c in baked)


def test_bake_keeps_aggregate_and_drops_kpi_interactions():
    (kpi,) = bake_envelope(_e5())
    assert "interactions" not in kpi
    assert kpi["aggregate"] == {"column": "headcount", "op": "sum"}


def test_premise_unresolvable_event_pointer_raises_without_the_strip():
    """Guards the premise: resolving the unstripped dump raises, so the pop is what keeps the bake alive."""
    from parrot.outputs.a2ui.baking import _resolve_value

    chart = _e1().components[0]
    dumped = chart.model_dump(by_alias=True, mode="json", exclude_none=True)
    assert "interactions" in dumped
    with pytest.raises(BakeError):
        _resolve_value(dumped, data_model={"rows": _ROWS}, scope_path="", index=None, optional_paths=set())


def test_overlay_context_is_not_static_data(enable_all_features):
    """Characterization: only ``interactions`` is stripped; an ordinary ``/$overlay`` prop still raises.

    This is a deferred limitation: the overlay spec must replace it with a static fallback or a pruning
    policy before overlays are enabled (AC18).
    """
    surface = _surface(Component(id="t", component="Text", text={"path": "/$overlay/customer"}), data_model={})
    with pytest.raises(BakeError):
        bake_envelope(surface)
