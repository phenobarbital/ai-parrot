"""FEAT-967 — FilterBar conformance: soft strip (this task), hard codes (TASK-6091), sources (TASK-6092)."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
_OPTS = [{"label": "A", "value": "a"}]


def _comp(**kw) -> Component:
    return Component.model_validate(kw)


def _strip(comps):
    return strip_unknown_props(comps, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)


def test_strip_v2_props_while_off(filterbar_v2_disabled):
    comp = _comp(
        id="fb",
        component="FilterBar",
        cascade=True,
        filters=[{"control": "chips", "optionsFrom": {}, "column": "c", "label": "L", "options": _OPTS}],
    )
    out, warns = _strip([comp])
    extra = out[0].model_extra
    assert "cascade" not in extra
    assert set(extra["filters"][0]) == {"column", "label", "options"}
    assert {w["prop"] for w in warns} == {"cascade", "filters.0.control", "filters.0.optionsFrom"}
    assert all(set(w) == {"code", "component", "path", "prop", "action"} for w in warns)
    assert all(w["code"] == "UNKNOWN_PROP" and w["action"] == "dropped" for w in warns)
    assert {w["path"] for w in warns} >= {"fb/filters.0.control", "fb/filters.0.optionsFrom"}
    assert "cascade" in comp.model_extra and "control" in comp.model_extra["filters"][0]  # input untouched
    issues = validate_components([comp], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, props_mode="raise")
    assert len(issues) == 3 and all(i["severity"] == "hard" for i in issues)


def test_strip_unknown_item_key_while_on(filterbar_v2):
    comp = _comp(id="fb", component="FilterBar", filters=[{"column": "c", "label": "L", "options": _OPTS, "bogus": 1}])
    issues = validate_components([comp], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert [i["code"] for i in issues] == ["UNKNOWN_PROP"]
    assert issues[0]["severity"] == "soft"
    out, warns = _strip([comp])
    assert "bogus" not in out[0].model_extra["filters"][0]
    assert [w["action"] for w in warns] == ["dropped"]


def test_date_format_gate(filterbar_v2_disabled, monkeypatch):
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

    def table():
        return _comp(
            id="t",
            component="DataTable",
            columns=[{"name": "a", "dateFormat": "M/D/YYYY", "title": "A"}, {"name": "b", "dateFormat": "Q/YYYY"}],
        )

    out, warns = _strip([table()])
    cols = out[0].model_extra["columns"]
    assert all("dateFormat" not in c for c in cols) and cols[0]["title"] == "A"
    assert [w["code"] for w in warns] == ["UNKNOWN_PROP", "UNKNOWN_PROP"]

    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"filterbar-v2"})
    out, warns = _strip([table()])
    cols = out[0].model_extra["columns"]
    assert cols[0]["dateFormat"] == "M/D/YYYY" and "dateFormat" not in cols[1]
    assert [(w["code"], w["prop"]) for w in warns] == [("INVALID_PROP_VALUE", "columns.1.dateFormat")]
    clear_model_cache()
