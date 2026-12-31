"""FEAT-985 D18 — the closed ``dashboard-parity`` gate: strips, requirement, byte-identical artifact."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.catalog import export, get_component
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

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
    def _set(*extra: str) -> None:
        clear_model_cache()
        monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | set(extra))

    yield _set
    monkeypatch.undo()
    clear_model_cache()


def _offered(name: str) -> dict:
    return ix.offered_schema(name, get_component(name).definition.schema_)


def _committed() -> dict:
    return json.loads((_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8"))


def test_dashboard_parity_closed_strips_props(gates):
    gates(ix.MAP_PARITY, ix.REPORT_PARITY)
    assert "sparkline" not in _offered("KPICard")["properties"]
    chart = _offered("Chart")["properties"]
    assert "tone" not in chart and "legendValues" not in chart
    args = ix.offered_reaction_args("openOverlay")["properties"]
    assert "subtitle" not in args and "size" not in args


def test_dashboard_parity_requires_both_gates(gates):
    gates(ix.DASHBOARD_PARITY)
    assert "sparkline" not in _offered("KPICard")["properties"]
    gates(ix.DASHBOARD_PARITY, ix.MAP_PARITY)
    assert "sparkline" not in _offered("KPICard")["properties"]
    gates(ix.DASHBOARD_PARITY, ix.REPORT_PARITY)
    assert "sparkline" not in _offered("KPICard")["properties"]
    gates(ix.DASHBOARD_PARITY, ix.MAP_PARITY, ix.REPORT_PARITY)
    assert "sparkline" in _offered("KPICard")["properties"]
    chart = _offered("Chart")["properties"]
    assert "tone" in chart and "legendValues" in chart
    args = ix.offered_reaction_args("openOverlay")["properties"]
    assert "subtitle" in args and "size" in args


def test_overlay_subtitle_size_gated(gates):
    gates()
    closed = ix.offered_reaction_args("openOverlay")
    assert "size" not in closed["properties"] and "subtitle" not in closed["properties"]
    gates(*RELEASE_1_10_0)
    committed = _committed()["functions"]["openOverlay"]["properties"]["args"]["properties"]
    assert ix.offered_reaction_args("openOverlay")["properties"] == committed
    gates(ix.DASHBOARD_PARITY, ix.MAP_PARITY, ix.REPORT_PARITY)
    args = ix.offered_reaction_args("openOverlay")["properties"]
    assert args["size"]["enum"] == ["narrow", "wide"] and "subtitle" in args


def test_closed_artifact_is_byte_identical():
    artifact, lock = export.render_artifact()
    assert artifact == (_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8")
    assert lock == (_SPEC_DIR / "version.lock").read_text(encoding="utf-8")


def test_closed_datatable_schema_is_todays(gates):
    gates()
    assert "totalColumn" not in _offered("DataTable")["properties"]
    gates(*RELEASE_1_10_0)
    assert _offered("DataTable") == {k: v for k, v in _committed()["components"]["DataTable"].items()
                                     if k not in ("allowedParents", "allowedChildren")}
    gates(ix.MAP_PARITY, ix.REPORT_PARITY)
    props = _offered("DataTable")["properties"]
    assert props["pivot"]["required"] == ["rows", "column", "measure"]
    assert "compare" not in json.dumps(props["variant"])
    assert "measures" not in props["pivot"]["properties"] and "delta" not in props["pivot"]["properties"]
    assert "totalColumn" not in props and "compare" not in props
    gates(ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY)
    props = _offered("DataTable")["properties"]
    assert props["pivot"]["required"] == ["column"]
    assert {"totalColumn", "compare"} <= set(props)
    assert {"measures", "delta"} <= set(props["pivot"]["properties"])
    assert "compare" in json.dumps(props["variant"])


def test_closed_map_schema_is_todays(gates):
    gates()
    assert "tone" not in _offered("Map")["$defs"]["MapLayer"]["properties"]
    gates(*RELEASE_1_10_0)
    assert _offered("Map") == {k: v for k, v in _committed()["components"]["Map"].items()
                               if k not in ("allowedParents", "allowedChildren")}
    gates(ix.MAP_PARITY, ix.REPORT_PARITY)
    out = _offered("Map")
    assert out["properties"]["framing"]["anyOf"][0]["enum"] == ["geo", "us-ca-insets"]
    layer = out["$defs"]["MapLayer"]["properties"]
    assert not {"tone", "splitFields", "splitDomain"} & set(layer)
    assert "MapSplitField" not in out["$defs"]
    gates(ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY)
    out = _offered("Map")
    assert {"tone", "splitFields", "splitDomain"} <= set(out["$defs"]["MapLayer"]["properties"])
    assert "MapSplitField" in out["$defs"]
    assert "us-insets" in out["properties"]["framing"]["anyOf"][0]["enum"]
