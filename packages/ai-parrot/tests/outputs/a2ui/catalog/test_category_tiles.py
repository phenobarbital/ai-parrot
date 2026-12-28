"""FEAT-1091: the ``category-tiles`` gate — Chart variant 'tiles', iconMap, defaultIcon, totalTile."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot.models.outputs import StructuredChartConfig
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
PROPS = {"iconMap", "defaultIcon", "totalTile"}
BASE = {"type": "bar", "x": "k", "y": ["v"]}
GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)


def _variant_values(schema: dict) -> set[str]:
    prop = schema["properties"]["variant"]
    return {v for b in [prop, *prop.get("anyOf", [])] for v in b.get("enum", [])}


def _chart(**kw) -> Component:
    return Component.model_validate({"id": "c", "component": "Chart", **BASE, **kw})


def _strip(**kw):
    out, findings = strip_unknown_props([_chart(**kw)], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    comp = out[0]
    comp = comp if isinstance(comp, dict) else comp.model_dump(by_alias=True, exclude_none=True)
    return comp, findings


@pytest.fixture
def gate_closed(monkeypatch):
    """The 1.8.0 production state: every FEAT-1091 gate closed (the closed path stays tested)."""
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0)
    yield
    clear_model_cache()


@pytest.fixture
def gate_open(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.CATEGORY_TILES})
    yield
    clear_model_cache()


def test_gate_constants_and_production_state():
    assert ix.CATEGORY_TILES == "category-tiles"
    assert set(ix.CATEGORY_TILE_PROPS) == PROPS and ix.CATEGORY_TILE_VARIANTS == ("tiles",)
    assert ix.CATEGORY_TILES in ix.ENABLED_FEATURES  # open since catalog 1.9.0 (navigator-svelte FEAT-1171)


def test_tiles_gated(gate_closed):
    offered = ix.offered_schema("Chart", CHART_SCHEMA)
    assert "tiles" not in _variant_values(offered) and not PROPS & set(offered["properties"])
    assert "tiles" in _variant_values(CHART_SCHEMA) and PROPS <= set(CHART_SCHEMA["properties"])


def test_open_gate_offers_tiles(gate_open):
    offered = ix.offered_schema("Chart", CHART_SCHEMA)
    assert "tiles" in _variant_values(offered) and PROPS <= set(offered["properties"])


def test_model_accepts_tiles_with_aliases():
    cfg = StructuredChartConfig.model_validate(
        {
            **BASE,
            "variant": "tiles",
            "iconMap": {"A": "lucide:briefcase"},
            "defaultIcon": "lucide:box",
            "totalTile": "All",
        }
    )
    assert cfg.icon_map == {"A": "lucide:briefcase"} and cfg.default_icon == "lucide:box" and cfg.total_tile == "All"
    assert StructuredChartConfig.model_validate({**BASE, "totalTile": True}).total_tile is True


def test_icon_names_and_map_size():
    with pytest.raises(ValidationError):
        StructuredChartConfig.model_validate({**BASE, "iconMap": {"A": "#ff0000"}})
    with pytest.raises(ValidationError):
        StructuredChartConfig.model_validate({**BASE, "defaultIcon": "Not An Icon"})
    with pytest.raises(ValidationError):
        StructuredChartConfig.model_validate({**BASE, "iconMap": {str(i): "lucide:box" for i in range(65)}})
    ok = {str(i): "lucide:box" for i in range(64)}
    assert len(StructuredChartConfig.model_validate({**BASE, "iconMap": ok}).icon_map) == 64


def test_gate_closed_drops_variant_and_props(gate_closed):
    comp, findings = _strip(variant="tiles", iconMap={"A": "lucide:box"}, totalTile=True)
    assert "variant" not in comp and not PROPS & set(comp)
    assert findings


def test_open_gate_keeps_valid_tiles(gate_open):
    comp, findings = _strip(variant="tiles", iconMap={"A": "lucide:box"}, defaultIcon="lucide:x", totalTile="All")
    assert comp["variant"] == "tiles" and PROPS <= set(comp)
    assert not findings


def test_off_variant_props_soft_strip(gate_open):
    comp, findings = _strip(variant="ranked", iconMap={"A": "lucide:box"}, totalTile=True)
    assert not PROPS & set(comp)
    assert len(findings) == 2


def test_bad_icons_soft_strip(gate_open):
    comp, findings = _strip(variant="tiles", iconMap={"A": "red"}, defaultIcon="BLUE")
    assert not PROPS & set(comp) and len(findings) == 2


def _click_issues(**kw):
    comps = [_chart(interactions={"pointClick": {"clear": {}}}, **kw)]
    return validate_components(comps, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)


def _codes(issues) -> set[str]:
    return {i.get("code") for i in issues}


def test_tiles_allow_point_click(gate_open, monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"cross-filter"})
    assert "EVENT_NOT_EMITTED_BY_VARIANT" not in _codes(_click_issues(variant="tiles"))
    assert "EVENT_NOT_EMITTED_BY_VARIANT" in _codes(_click_issues(variant="ranked"))


# FEAT-1091 review fixes (independent codex review, 2026-12-28).


def test_tiles_keep_category_order(gate_open):
    """categoryOrder is the tile order on variant 'tiles', so it is kept without category colouring."""
    comp, findings = _strip(variant="tiles", categoryOrder=["A", "B"])
    assert comp.get("categoryOrder") == ["A", "B"] and not findings


def test_icon_map_keys_named_path_or_call_are_validated(gate_open):
    """A literal iconMap whose category is literally 'path' or 'call' is still checked, not taken for a binding."""
    comp, findings = _strip(variant="tiles", iconMap={"path": "red"})
    assert "iconMap" not in comp and findings
    comp, findings = _strip(variant="tiles", iconMap={"call": "lucide:phone"})
    assert comp.get("iconMap") == {"call": "lucide:phone"} and not findings


def test_tiles_emit_point_click_only_and_never_drill(gate_open):
    """The tiles click exception covers pointClick only: blankClick and drill stay refused."""
    blank = [_chart(variant="tiles", interactions={"blankClick": {"clear": {}}})]
    assert validate_components(blank, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    drill = [_chart(variant="tiles", x="pos", drill={"levels": ["pos", "name"]})]
    assert validate_components(drill, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
