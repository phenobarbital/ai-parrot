"""FEAT-950 Module 3: ``KPICard.aggregate`` hard checks (D22)."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component


def _c(**kw) -> Component:
    return Component.model_validate(kw)


def _kpi(aggregate):
    return _c(id="k", component="KPICard", label="a", value=1, aggregate=aggregate)


def _check(comps, **kw):
    return validate_components(comps, origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID, **kw)


TABLE = _c(id="t", component="DataTable", columns=[{"name": "a"}])
CHART = _c(id="c", component="Chart", type="bar", x="a", y=["b"])
GOOD = {"source": "t", "column": "a", "fn": "sum"}


def test_valid_aggregate(phase1):
    assert _check([_kpi(GOOD), TABLE]) == []
    assert _check([_kpi({**GOOD, "source": "c"}), CHART]) == []


@pytest.mark.parametrize("fn", ["sum", "count", "avg", "min", "max", "countDistinct"])
def test_all_functions(phase1, fn):
    assert _check([_kpi({**GOOD, "fn": fn}), TABLE]) == []


def test_invalid_shapes(phase1):
    for bad in ("sum", {"source": "t", "column": "a"}, {**GOOD, "fn": "median"}, {**GOOD, "column": 3}, {"column": "a", "fn": "sum"}):
        issues = _check([_kpi(bad), TABLE])
        assert issues and issues[0]["code"] == "AGGREGATE_INVALID" and issues[0]["severity"] == "hard", bad


def test_dangling_and_wrong_type(phase1):
    assert _check([_kpi({**GOOD, "source": "ghost"}), TABLE])[0]["code"] == "AGGREGATE_SOURCE_DANGLING"
    text = _c(id="x", component="Text", text="t")
    assert _check([_kpi({**GOOD, "source": "x"}), text])[0]["code"] == "AGGREGATE_SOURCE_DANGLING"


def test_path_source_checked_against_data_model(phase1):
    kpi = _kpi({**GOOD, "source": "/rows"})
    assert _check([kpi], data_model={"rows": [{"a": 1}]}) == []
    assert _check([kpi], data_model={"rows": 5})[0]["code"] == "AGGREGATE_SOURCE_DANGLING"
    assert _check([kpi], data_model={})[0]["code"] == "AGGREGATE_SOURCE_DANGLING"
    issues = _check([kpi])  # no data model: reported, not raised
    assert issues[0]["severity"] == "diagnostic"


def test_partial_update_without_snapshot_skips_absent_source(phase1):
    issues = _check([_kpi({**GOOD, "source": "elsewhere"})], is_update=True)
    assert {i["code"] for i in issues} == {"VALIDATION_CONTEXT_INCOMPLETE"}
    existing = {"t": TABLE}
    assert _check([_kpi(GOOD)], is_update=True, existing_components=existing) == []


def test_aggregate_is_unknown_prop_while_gate_closed(monkeypatch):
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    clear_model_cache()
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset())  # explicit closed state
    issues = _check([_kpi(GOOD), TABLE])
    assert [i["code"] for i in issues] == ["UNKNOWN_PROP"] and issues[0]["severity"] == "soft"
