"""FEAT-1091: the thermometer-targets / category-tiles prose segments of CHART_INSTRUCTIONS follow their gates."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide

TARGETS = "`targetField`"
TILES = "`iconMap`"


def test_segments_are_authored_in_the_raw_text():
    assert "⟦thermometer-targets|" in CHART_INSTRUCTIONS and "⟦category-tiles|" in CHART_INSTRUCTIONS


def test_segments_hidden_while_closed():
    text = ix.render_instructions(CHART_INSTRUCTIONS)
    assert TARGETS not in text and TILES not in text and "⟦" not in text


def test_thermometer_segment_shown_when_open(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MICRO_CHARTS, ix.THERMOMETER_TARGETS})
    text = ix.render_instructions(CHART_INSTRUCTIONS)
    assert TARGETS in text and "`targetStrip`" in text and TILES not in text


def test_tiles_segment_shown_when_open(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.CATEGORY_TILES})
    text = ix.render_instructions(CHART_INSTRUCTIONS)
    assert TILES in text and "`totalTile`" in text and TARGETS not in text


def test_thermometer_segment_needs_micro_charts(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", (ix.ENABLED_FEATURES - {ix.MICRO_CHARTS}) | {ix.THERMOMETER_TARGETS})
    assert TARGETS not in ix.render_instructions(CHART_INSTRUCTIONS)


def test_guide_fits_with_both_gates_open():
    features = frozenset(ix.ENABLED_FEATURES | {ix.THERMOMETER_TARGETS, ix.CATEGORY_TILES})
    assert len(build_guide(features)) <= GUIDE_MAX_CHARS
