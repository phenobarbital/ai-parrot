"""FEAT-950 System A props: schema, prose and ``lower()`` (KPICard, InfoCard, DataTable, Chart)."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog.parrot.kpicard import KPICARD_INSTRUCTIONS, KPICARD_SCHEMA, KPICardComponent
from parrot.outputs.a2ui.models import Component

# --- KPICard (TASK-5964) --------------------------------------------------------------------


def _lower(**props):
    return KPICardComponent().lower(Component(id="k", component="KPICard", **props), {})


def test_kpicard_schema_new_props():
    p = KPICARD_SCHEMA["properties"]
    assert p["sub"]["maxLength"] == 80 and p["tag"]["maxLength"] == 24
    assert set(p["aggregate"]["properties"]["fn"]["enum"]) == {"sum", "count", "avg", "min", "max", "countDistinct"}
    assert p["tone"]["enum"] == ["good", "warn", "bad", "hl", "neutral"]
    assert p["thresholds"]["required"] == ["goodAt", "warnAt", "direction"]
    assert p["target"]["type"] == "number"
    assert set(p["interactions"]["properties"]) == {"kpiClick"}


def test_kpicard_prose_names_props():
    for tok in ("`sub`", "`tone`", "`thresholds`", "`tag`", "`target`", "`aggregate`", "`interactions`"):
        assert tok in KPICARD_INSTRUCTIONS


def test_kpicard_lower_backward_compatible():
    base = _lower(label="Revenue", value=42, unit="USD")
    again = _lower(label="Revenue", value=42, unit="USD", thresholds={"goodAt": 1, "warnAt": 0, "direction": "higher"},
                   tag="x", target=3, aggregate={"source": "t", "column": "c", "fn": "sum"},
                   interactions={"kpiClick": {"functionCall": {"call": "clear"}}})
    assert base.model_dump() == again.model_dump()


def test_kpicard_lower_sub_and_tone():
    tree = _lower(label="Open", value=3, sub="14 still open", tone="warn")
    texts = [c for c in tree.child.children]
    roles = [c.metadata.extensions.model_dump()["parrot_role"] for c in texts]
    assert roles == ["label", "sub", "value"]
    assert texts[1].text == "14 still open"
    assert tree.metadata.extensions.model_dump()["parrot_tone"] == "warn"



# --- DataTable (TASK-5966) ------------------------------------------------------------------

import jsonschema  # noqa: E402

from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # noqa: E402
from parrot.outputs.a2ui.catalog.parrot._interactions import offered_schema  # noqa: E402
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS, DATATABLE_SCHEMA  # noqa: E402


def test_datatable_new_props(monkeypatch):
    assert "ledger" in DATATABLE_SCHEMA["properties"]["style"]["enum"]
    assert DATATABLE_SCHEMA["properties"]["groupBy"]["maxItems"] == 4
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    assert offered_schema("DataTable", DATATABLE_SCHEMA)["properties"]["groupBy"]["maxItems"] == 2
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"cross-filter", "nested-grouping"}))
    assert offered_schema("DataTable", DATATABLE_SCHEMA)["properties"]["groupBy"]["maxItems"] == 4
    assert DATATABLE_SCHEMA["properties"]["groupBy"]["maxItems"] == 4


def test_datatable_full_contract_interactions():
    assert set(DATATABLE_SCHEMA["properties"]["interactions"]["properties"]) == {"rowClick", "cellClick"}


def test_datatable_formats_reject_legacy_threshold_shape():
    formats = DATATABLE_SCHEMA["properties"]["formats"]
    v = jsonschema.Draft202012Validator(formats)
    ok = {"state": {"kind": "threshold", "thresholds": {"goodAt": 9, "warnAt": 5, "direction": "higher"}}}
    assert v.is_valid(ok)
    assert v.is_valid({"a": {"kind": "badge"}, "b": {"kind": "bar", "max": 10}, "c": {"kind": "heat"}})
    assert not v.is_valid({"state": {"kind": "threshold", "good": 9, "warn": 5, "higherIsBetter": True}})


def test_datatable_prose_names_props():
    for tok in ("`ledger`", "`variant`", "`groupBy`", "`measures`", "`pivot`", "`formats`", "`title`", "`interactions`"):
        assert tok in DATATABLE_INSTRUCTIONS


# --- Chart / Map (TASK-5967) ----------------------------------------------------------------

import pytest  # noqa: E402

from parrot.models.outputs import StructuredChartConfig, ToneThresholds  # noqa: E402
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS, CHART_SCHEMA  # noqa: E402
from parrot.outputs.a2ui.catalog.parrot.map import MAP_INSTRUCTIONS  # noqa: E402


def _strip_titles(node):
    if isinstance(node, dict):
        out = {k: _strip_titles(v) for k, v in node.items() if k not in ("title", "description")}
        if "enum" in out:
            out.pop("type", None)  # pydantic adds "type": "string" beside a Literal enum
        return out
    if isinstance(node, list):
        return [_strip_titles(v) for v in node]
    return node


def test_chart_new_props_and_no_drill(enable_all_features):
    p = CHART_SCHEMA["properties"]
    assert {"centerText", "endLabels", "rank", "thresholds", "variant", "limit", "interactions"} <= set(p)
    assert "drill" not in StructuredChartConfig.model_fields
    assert "drill" not in StructuredChartConfig.model_json_schema()["properties"]


def test_chart_schema_has_no_drill_by_default():
    assert "drill" not in CHART_SCHEMA["properties"]
    assert "interactions" not in StructuredChartConfig.model_json_schema()["properties"]


def test_chart_aliases_and_limits():
    cfg = StructuredChartConfig(type="donut", x="a", y=["b"], data=[{"a": 1, "b": 2}], centerText={"value": "total"},
                                endLabels="value-pct", rank=True, variant="ranked", limit=3,
                                thresholds={"goodAt": 1, "warnAt": 0, "direction": "higher"})
    dumped = cfg.model_dump(by_alias=True, exclude_none=True)
    assert dumped["centerText"] == {"value": "total"} and dumped["endLabels"] == "value-pct"
    assert dumped["thresholds"]["goodAt"] == 1
    with pytest.raises(ValueError):
        StructuredChartConfig(type="bar", x="a", y=["b"], data=[], limit=0)
    with pytest.raises(ValueError):
        StructuredChartConfig(type="bar", x="a", y=["b"], data=[], centerText={"value": "x" * 17})
    with pytest.raises(ValueError):
        StructuredChartConfig(type="bar", x="a", y=["b"], data=[], variant="bogus")


def test_tone_thresholds_single_definition():
    assert _strip_titles(ToneThresholds.model_json_schema(by_alias=True)) == _strip_titles(ix.TONE_THRESHOLDS_SCHEMA)


def test_chart_and_map_prose():
    for tok in ("`centerText`", "`endLabels`", "`rank`", "`thresholds`", "`variant`", "`limit`", "`interactions`",
                "`pointClick`", "`blankClick`"):
        assert tok in CHART_INSTRUCTIONS
    assert "donut only" in CHART_INSTRUCTIONS
    assert "Map takes no `interactions`" in MAP_INSTRUCTIONS
