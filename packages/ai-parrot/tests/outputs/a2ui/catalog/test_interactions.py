"""FEAT-950 Module 1 — interaction vocabulary, phase functions, reactions."""

import copy

import pytest

from parrot.outputs.a2ui.catalog import get_function, list_functions
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.kpicard import KPICARD_SCHEMA


def test_all_seven_registered():
    defs = {d.name: d for d in list_functions() if d.catalog_id == DEFAULT_CATALOG_ID}
    assert set(ix.DEFINED_REACTIONS) <= set(defs)
    for name in ix.DEFINED_REACTIONS:
        d = defs[name]
        assert d.allowed_callers == "rendererOnly"
        assert d.requires_user_activation is True
        assert d.return_type == "void"


def test_gate_starts_closed():
    assert ix.ENABLED_FEATURES == frozenset() and ix.shipped_reactions() == frozenset()


def test_phase_functions_flip(phase1, monkeypatch):
    assert ix.shipped_reactions() == {"setFilter", "clear"} and ix.max_group_levels() == 2
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"cross-filter", "nested-grouping"}))
    assert ix.max_group_levels() == 4


def test_set_filter_args():
    schema = get_function("setFilter").args_schema
    assert schema["required"] == ["column", "values"]
    assert schema["properties"]["values"]["minItems"] == 1
    assert schema["properties"]["excludeSelf"]["default"] is True
    assert schema["properties"]["mode"]["default"] == "replace"
    desc = schema["description"]
    assert "single-select" in desc and "clears the column's filter" in desc and "multi-select" in desc


def test_clear_scope_enum_exact():
    assert ix.reaction_args_schema("clear")["properties"]["scope"]["enum"] == ["filters", "all"]


def test_open_overlay_content_id_is_literal():
    prop = ix.reaction_args_schema("openOverlay")["properties"]["contentId"]
    assert prop["type"] == "string" and "oneOf" not in prop


def test_event_reaction_matrix():
    assert ix.EVENT_REACTIONS["Chart"]["pointClick"] >= {"setFilter", "clear", "drillInto"}
    assert ix.EVENT_FEATURE[("Chart", "pointClick")] == "cross-filter"
    assert ix.EVENT_FEATURE[("DataTable", "rowClick")] == "cross-filter"
    assert ix.EVENT_FEATURE[("KPICard", "kpiClick")] == "cross-filter"
    assert ix.EVENT_FEATURE[("DataTable", "cellClick")] == "overlays"
    assert ix.EVENT_FEATURE[("Map", "featureClick")] == "overlays"


def test_tone_thresholds_single_definition():
    assert ix.TONE_THRESHOLDS_SCHEMA["required"] == ["goodAt", "warnAt", "direction"]
    assert ix.TONE_THRESHOLDS_SCHEMA["properties"]["direction"]["enum"] == ["higher", "lower"]


def test_closed_gate_offers_no_interactions():
    for comp in ("Chart", "DataTable", "KPICard", "Map"):
        assert ix.interactions_schema(comp) is None
        assert "interactions" not in ix.offered_schema(comp, {"properties": {"interactions": {}}})["properties"]


def test_interactions_schema_phase1(phase1):
    s = ix.interactions_schema("Chart")
    assert set(s["properties"]) == {"pointClick", "blankClick"}
    assert s["additionalProperties"] is False
    assert set(ix.interactions_schema("DataTable")["properties"]) == {"rowClick"}
    assert ix.interactions_schema("Map") is None
    assert ix.interactions_schema("InfoCard") is None
    full = ix.interactions_schema("DataTable", enabled_only=False)
    assert set(full["properties"]) == {"rowClick", "cellClick"}
    one = s["properties"]["pointClick"]["oneOf"][1]
    assert one["maxItems"] == ix.MAX_ACTIONS_PER_EVENT == 3


def test_offered_schema_does_not_mutate_and_prunes_aggregate(phase1, monkeypatch):
    src = {"properties": {"aggregate": {}, "interactions": {"x": 1}, "groupBy": {"type": "array"}}}
    before = copy.deepcopy(src)
    out = ix.offered_schema("KPICard", src)
    assert src == before
    assert "aggregate" in out["properties"]
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    assert "aggregate" not in ix.offered_schema("KPICard", src)["properties"]
    assert ix.offered_schema("DataTable", src)["properties"]["groupBy"]["maxItems"] == 2
    assert KPICARD_SCHEMA is not None


def test_fixture_restores_state(enable_all_features):
    assert "drill" in __import__(
        "parrot.outputs.a2ui.catalog.parrot.chart", fromlist=["CHART_SCHEMA"]
    ).CHART_SCHEMA["properties"]
    assert ix.max_group_levels() == 4


def test_state_restored_after_fixtures():
    from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA

    assert ix.ENABLED_FEATURES == frozenset()
    assert "drill" not in CHART_SCHEMA["properties"]
