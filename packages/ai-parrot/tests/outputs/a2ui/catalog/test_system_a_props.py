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
