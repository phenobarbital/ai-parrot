"""FEAT-983 D1/D10: DataAgent's chart schema never advertises ``interactions`` or ``drill``."""

from __future__ import annotations


def test_never_advertises_drill_or_interactions(enable_all_features):
    from parrot.models.outputs import StructuredChartConfig

    assert "drill" not in StructuredChartConfig.model_fields
    props = StructuredChartConfig.model_json_schema()["properties"]
    assert "drill" not in props and "interactions" not in props


def test_catalog_schema_offers_drill_only_when_open(enable_all_features, monkeypatch):
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
    from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA

    assert "drill" in ix.offered_schema("Chart", CHART_SCHEMA)["properties"]
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {"drill"})
    assert "drill" not in ix.offered_schema("Chart", CHART_SCHEMA)["properties"]


def test_drill_aggregate_enum_matches_validator():
    from parrot.outputs.a2ui.catalog._conformance import _AGGREGATE_FNS
    from parrot.outputs.a2ui.catalog.parrot._interactions import DRILL_SCHEMA

    assert tuple(DRILL_SCHEMA["properties"]["aggregate"]["enum"]) == _AGGREGATE_FNS
