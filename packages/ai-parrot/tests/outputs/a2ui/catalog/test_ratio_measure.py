"""FEAT-977 TASK-6144: the ratio measure behind the ``ratio-subtotals`` gate."""

from __future__ import annotations

import copy

import pytest

from parrot.outputs.a2ui.catalog._conformance import _check_measures
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS as INSTRUCTIONS, DATATABLE_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES

RATIO = {"field": "margin", "aggregate": "ratio", "numerator": "ebitda", "denominator": "revenue"}


def _table(measures, variant="grouped"):
    return {
        "id": "t",
        "component": "DataTable",
        "variant": variant,
        "columns": [{"name": "revenue"}, {"name": "ebitda"}, {"name": "margin"}],
        "measures": measures,
    }


def _run(comp):
    findings: list = []
    _check_measures(comp, findings)
    return findings


def _measure_props(schema):
    return schema["properties"]["measures"]["items"]["properties"]


@pytest.fixture
def gate_open(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"ratio-subtotals"}))


def test_gate_constant_and_production_state():
    assert ix.RATIO_SUBTOTALS == "ratio-subtotals" and "ratio-subtotals" in ix.ENABLED_FEATURES  # opened in 1.8.0


def test_full_schema_carries_ratio():
    props = _measure_props(DATATABLE_SCHEMA)
    assert "ratio" in props["aggregate"]["enum"] and {"numerator", "denominator"} <= set(props)
    assert DATATABLE_SCHEMA["properties"]["measures"]["items"]["additionalProperties"] is False


def test_offered_schema_closed_hides_ratio(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    before = copy.deepcopy(DATATABLE_SCHEMA)
    props = _measure_props(ix.offered_schema("DataTable", DATATABLE_SCHEMA))
    assert "ratio" not in props["aggregate"]["enum"] and "sum" in props["aggregate"]["enum"]
    assert "numerator" not in props and "denominator" not in props
    assert DATATABLE_SCHEMA == before


def test_offered_schema_open_keeps_ratio(gate_open):
    props = _measure_props(ix.offered_schema("DataTable", DATATABLE_SCHEMA))
    assert "ratio" in props["aggregate"]["enum"] and {"numerator", "denominator"} <= set(props)


def test_valid_ratio_kept(gate_open):
    comp = _table([{"field": "revenue", "aggregate": "sum"}, dict(RATIO)])
    assert _run(comp) == [] and len(comp["measures"]) == 2


def test_closed_gate_drops_ratio(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    comp = _table([dict(RATIO)])
    findings = _run(comp)
    assert comp["measures"] == []
    assert findings[0]["code"] == "INVALID_PROP_VALUE" and findings[0]["prop"] == "measures.0"
    assert findings[0]["action"] == "dropped"


def test_non_grouped_variant_drops_ratio(gate_open):
    comp = _table([dict(RATIO)], variant="pivot")
    assert len(_run(comp)) == 1 and comp["measures"] == []


@pytest.mark.parametrize("missing", ["numerator", "denominator"])
def test_missing_operand_drops_ratio(gate_open, missing):
    measure = {k: v for k, v in RATIO.items() if k != missing}
    comp = _table([measure])
    assert len(_run(comp)) == 1 and comp["measures"] == []


def test_dangling_operand_drops_ratio(gate_open):
    comp = _table([{**RATIO, "denominator": "nope"}])
    assert len(_run(comp)) == 1 and comp["measures"] == []


def test_operand_may_name_another_measure(gate_open):
    comp = _table([{"field": "cost", "aggregate": "sum"}, {**RATIO, "numerator": "cost"}])
    assert _run(comp) == []


def test_operands_on_non_ratio_measure_dropped(gate_open):
    comp = _table([{"field": "revenue", "aggregate": "sum", "numerator": "ebitda"}])
    assert len(_run(comp)) == 1 and comp["measures"] == []


def test_only_bad_measure_dropped_and_indices_stay(gate_open):
    comp = _table([{"field": "revenue", "aggregate": "sum"}, {**RATIO, "denominator": "nope"}, dict(RATIO)])
    findings = _run(comp)
    assert [f["prop"] for f in findings] == ["measures.1"] and len(comp["measures"]) == 2


def test_instructions_gated(monkeypatch, gate_open):
    assert "Σnumerator" in ix.render_instructions(INSTRUCTIONS)
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    assert "Σnumerator" not in ix.render_instructions(INSTRUCTIONS)


def test_fixture_is_fixture_only_and_group_ratio_differs_from_mean():
    example = EXAMPLES["ratio_subtotals"]
    assert example["guide"] is False and example["requires"] == frozenset({"ratio-subtotals"})
    rows = [r for r in example["surface"]["createSurface"]["dataModel"]["margin"] if r["region"] == "South"]
    weighted = sum(r["ebitda"] for r in rows) / sum(r["revenue"] for r in rows)
    mean = sum(r["margin"] for r in rows) / len(rows)
    assert abs(weighted - mean) > 0.05


def test_fixture_validates_with_all_features(enable_all_features):
    from parrot.outputs.a2ui.catalog import validate_envelope
    from parrot.outputs.a2ui.catalog.base import ProducerOrigin
    from parrot.outputs.a2ui.models import CreateSurface

    envelope = CreateSurface.model_validate(EXAMPLES["ratio_subtotals"]["surface"]["createSurface"])
    validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")


def test_fixture_fails_while_gate_closed(monkeypatch):
    from parrot.outputs.a2ui.catalog import validate_envelope
    from parrot.outputs.a2ui.catalog.base import ProducerOrigin
    from parrot.outputs.a2ui.models import CreateSurface

    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    envelope = CreateSurface.model_validate(EXAMPLES["ratio_subtotals"]["surface"]["createSurface"])
    with pytest.raises(Exception):
        validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")
