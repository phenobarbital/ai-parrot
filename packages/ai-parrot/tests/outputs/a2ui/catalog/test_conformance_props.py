"""FEAT-950 Module 3 (props half): strip semantics, soft findings, context resolution."""

from __future__ import annotations

import copy
import re

import pytest

from parrot.outputs.a2ui.catalog import (
    CatalogError,
    list_components,
    register_component,
    unregister_component,
)
from parrot.outputs.a2ui.catalog._conformance import (
    COMMON_PROPS,
    STRIP_COMPONENTS,
    component_refs,
    strip_unknown_props,
    validate_components,
)
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
TOOL = ProducerOrigin.TOOL


def _comp(**kw) -> Component:
    return Component.model_validate(kw)


def _strip(comps, origin=LLM, surface=DEFAULT_CATALOG_ID):
    return strip_unknown_props(comps, origin=origin, surface_catalog_id=surface)


def _extra(c):
    return c.model_extra if isinstance(c, Component) else c


def test_strip_semantics():
    comps = [_comp(id="root", component="KPICard", label="a", value=1, tonee="good", sub="x" * 81)]
    out, warns = _strip(comps)
    assert "tonee" not in (out[0].model_extra or {}) and len(out[0].model_extra["sub"]) == 80 and warns
    by_prop = {w["prop"]: w for w in warns}
    assert by_prop["tonee"]["action"] == "dropped" and by_prop["sub"]["action"] == "truncated"
    assert set(by_prop["tonee"]) == {"code", "component", "path", "prop", "action"}
    assert comps[0].model_extra["tonee"] == "good"  # input untouched


def test_strip_gate_leaves_other_components():
    comps = [
        _comp(id="a", component="Timeline", bogus=1),
        _comp(id="c", component="Map", bogus=1),
        _comp(id="d", component="Column", bogus=1, children=["a"]),
    ]
    out, warns = _strip(comps)
    assert warns == [] and all(o is c for o, c in zip(out, comps))
    assert STRIP_COMPONENTS == {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery"}


def test_unknown_prop_message_and_hint():
    issues = validate_components(
        [_comp(id="k", component="KPICard", label="a", value=1, tonee="good")],
        origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID,
    )
    assert len(issues) == 1 and issues[0]["code"] == "UNKNOWN_PROP" and issues[0]["severity"] == "soft"
    assert "Did you mean 'tone'?" in issues[0]["message"] and "Allowed props:" in issues[0]["message"]
    raised = validate_components(
        [_comp(id="k", component="KPICard", label="a", value=1, tonee="good")],
        origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, props_mode="raise",
    )
    assert raised[0]["severity"] == "hard"


def test_d18_actions():
    comps = [
        _comp(id="k", component="KPICard", label="a", value=1, tone="bogus",
              thresholds={"goodAt": 1, "warnAt": 5, "direction": "higher"}, tag="t" * 30),
        _comp(id="i", component="InfoCard", title="t", variant="huge", eyebrow="e" * 60),
    ]
    out, warns = _strip(comps)
    k, i = out
    assert "tone" not in k.model_extra and "thresholds" not in k.model_extra and len(k.model_extra["tag"]) == 24
    assert "variant" not in i.model_extra and len(i.model_extra["eyebrow"]) == 48
    assert {w["action"] for w in warns} == {"dropped", "truncated"}
    assert all(w["code"] == "INVALID_PROP_VALUE" for w in warns)


def test_thresholds_valid_and_lower_direction():
    ok = _comp(id="k", component="KPICard", label="a", value=1, thresholds={"goodAt": 1, "warnAt": 5, "direction": "lower"})
    _, warns = _strip([ok])
    assert warns == []


def test_binding_values_never_checked():
    c = _comp(id="k", component="KPICard", label="a", value=1, tone={"path": "/t"}, sub={"path": "/s"})
    assert _strip([c])[1] == []


def test_groupby_truncated_to_levels(monkeypatch):
    c = _comp(id="t", component="DataTable", columns=[{"name": "a"}], groupBy=["a", "b", "c"])
    out, warns = _strip([c])  # the real gate (TASK-6150): 3 levels kept
    assert out[0].model_extra["groupBy"] == ["a", "b", "c"] and warns == []
    five = _comp(id="t", component="DataTable", columns=[{"name": "a"}], groupBy=["a", "b", "c", "d", "e"])
    out, warns = _strip([five])
    assert out[0].model_extra["groupBy"] == ["a", "b", "c", "d"] and warns[0]["action"] == "truncated"
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())  # closed gate: 2 levels
    out, warns = _strip([c])
    assert out[0].model_extra["groupBy"] == ["a", "b"] and warns[0]["action"] == "truncated"


def test_chart_nested_caps_and_drill_stripped_when_off(gates_1_7_0):
    c = _comp(id="c", component="Chart", type="donut", x="a", y=["b"],
              centerText={"value": "v" * 20, "caption": "c" * 40}, drill={"levels": ["a", "b"]})
    out, warns = _strip([c])
    extra = out[0].model_extra
    assert "drill" not in extra
    assert len(extra["centerText"]["value"]) == 16 and len(extra["centerText"]["caption"]) == 32
    assert {w["prop"] for w in warns} == {"drill", "centerText.value", "centerText.caption"}


def test_drill_kept_with_all_features(enable_all_features):
    c = _comp(id="c", component="Chart", type="bar", x="a", y=["b"], drill={"levels": ["a", "b"]})
    assert _strip([c])[1] == []


def test_aggregate_unknown_while_gate_closed_and_known_when_open(phase1):
    c = _comp(id="k", component="KPICard", label="a", value=1, aggregate={"source": "t", "column": "c", "fn": "sum"})
    assert _strip([c])[1] == []


def test_aggregate_stripped_when_gate_closed(monkeypatch):
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    clear_model_cache()
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset())  # explicit closed state
    c = _comp(id="k", component="KPICard", label="a", value=1, aggregate={"source": "t", "column": "c", "fn": "sum"})
    out, warns = _strip([c])
    assert "aggregate" not in out[0].model_extra and warns[0]["code"] == "UNKNOWN_PROP"


def test_interactions_never_removed():
    c = _comp(id="k", component="KPICard", label="a", value=1,
              interactions={"kpiClick": {"functionCall": {"call": "setFilter"}}})
    out, warns = _strip([c])
    assert warns == [] and "interactions" in out[0].model_extra


def test_strip_accepts_dicts():
    d = {"id": "k", "component": "KPICard", "label": "a", "value": 1, "tonee": "x"}
    snapshot = copy.deepcopy(d)
    out, warns = _strip([d])
    assert out[0] == {"id": "k", "component": "KPICard", "label": "a", "value": 1} and warns
    assert d == snapshot


def test_enum_invalid_on_required_prop_is_kept_but_reported():
    c = _comp(id="c", component="Chart", type="bogus", x="a", y=["b"])
    out, warns = _strip([c])
    assert out[0].model_extra["type"] == "bogus" and warns[0]["action"] == "kept"


# --- Text extension allow-list ---------------------------------------------------------------


def _text(**ext):
    return _comp(id="t", component="Text", text="hi", metadata={"extensions": ext})


def test_text_allow_list_llm():
    ok = _text(parrot_role="callout", parrot_tone="good", parrot_optional=True)
    assert _strip([ok])[1] == []
    out, warns = _strip([_text(parrot_role="callout", parrot_foo=1, parrot_tone="weird")])
    assert {w["code"] for w in warns} == {"UNKNOWN_EXTENSION", "INVALID_PROP_VALUE"}
    ext = out[0].model_dump(by_alias=True, exclude_unset=True)["metadata"]["extensions"]
    assert ext == {"parrot_role": "callout"}
    out, warns = _strip([_text(parrot_role="value")])
    assert warns and warns[0]["code"] == "UNKNOWN_EXTENSION"


def test_deterministic_emitters_may_use_parrot_role():
    c = _text(parrot_role="label", parrot_unit="x")
    assert _strip([c], origin=TOOL)[1] == []
    assert validate_components([c], origin=TOOL, surface_catalog_id=DEFAULT_CATALOG_ID) == []


def test_other_components_extensions_never_checked():
    c = _comp(id="k", component="KPICard", label="a", value=1, metadata={"extensions": {"parrot_variant": "x", "parrot_grid": 1}})
    assert _strip([c])[1] == []


# --- context resolution (D23) ----------------------------------------------------------------


def test_context_resolution_and_origin():
    explicit = _comp(id="k", component="KPICard", catalogId=DEFAULT_CATALOG_ID, label="a", value=1, tonee=1)
    inherited = _comp(id="j", component="KPICard", label="a", value=1, tonee=1)
    assert len(_strip([explicit], surface="https://other/v1")[1]) == 1
    assert len(_strip([inherited], surface=DEFAULT_CATALOG_ID)[1]) == 1
    assert _strip([inherited], surface="https://other/v1")[1] == []
    # unresolved catalog: left untouched, no findings
    assert _strip([inherited], surface=None)[1] == []
    for origin in (TOOL, LLM):
        for mode in ("report", "raise"):
            issues = validate_components([inherited], origin=origin, surface_catalog_id=DEFAULT_CATALOG_ID, props_mode=mode)
            assert [i["code"] for i in issues] == ["UNKNOWN_PROP"]
            assert issues[0]["severity"] == ("hard" if mode == "raise" else "soft")


def test_same_name_in_two_catalogs_keeps_own_props():
    other = "https://other.test/catalogs/v1"

    @register_component("KPICard", catalog_id=other)
    class _OtherKPI:
        SCHEMA = {"type": "object", "properties": {"mine": {"type": "string"}}}

        def lower(self, component, data_model):  # pragma: no cover
            raise NotImplementedError

    try:
        mine = _comp(id="o", component="KPICard", catalogId=other, mine="x", extra_prop=1)
        parrot = _comp(id="p", component="KPICard", label="a", value=1, mine="x")
        out, warns = _strip([mine, parrot], surface=DEFAULT_CATALOG_ID)
        assert out[0] is mine  # other catalog: not part of the gate, untouched
        assert [w["prop"] for w in warns] == ["mine"] and warns[0]["path"].startswith("p/")
    finally:
        unregister_component("KPICard", other)


# --- partial updates (D24) ---------------------------------------------------------------------


def test_update_without_snapshot_is_incomplete_diagnostic():
    patch = [_comp(id="k", component="KPICard", label="a", value=1, tonee=1)]
    issues = validate_components(patch, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, is_update=True, props_mode="raise")
    codes = {i["code"]: i for i in issues}
    assert codes["VALIDATION_CONTEXT_INCOMPLETE"]["severity"] == "diagnostic"
    assert codes["UNKNOWN_PROP"]["severity"] == "hard"


def test_snapshot_requires_update():
    with pytest.raises(ValueError):
        validate_components([], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID,
                            existing_components={"root": _comp(id="root", component="Column")})


def test_snapshot_merge_does_not_mutate_and_scopes_origin_rules():
    existing = {"t": _text(parrot_foo=1), "root": _comp(id="root", component="Column", children=["t"])}
    snapshot = copy.deepcopy({k: v.model_dump() for k, v in existing.items()})
    patch = [_comp(id="k", component="KPICard", label="a", value=1)]
    issues = validate_components(patch, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID,
                                 is_update=True, existing_components=existing)
    assert issues == []  # unchanged TOOL-authored Text is not retroactively restricted
    assert {k: v.model_dump() for k, v in existing.items()} == snapshot
    replacing = [_text(parrot_foo=1)]
    issues = validate_components(replacing, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID,
                                 is_update=True, existing_components=existing)
    assert [i["code"] for i in issues] == ["UNKNOWN_EXTENSION"]


def test_component_refs_tabs_and_modal():
    tabs = _comp(id="t", component="Tabs", tabs=[{"title": "a", "child": "x"}, {"title": "b", "child": "y"}])
    modal = _comp(id="m", component="Modal", trigger="x", content="y")
    col = _comp(id="c", component="Column", children=["a", "b"])
    assert component_refs(tabs) == ["x", "y"] and component_refs(modal) == ["y"] and component_refs(col) == ["a", "b"]
    assert "id" in COMMON_PROPS


# --- INSTRUCTIONS props are in SCHEMA (D18 widening gate) ------------------------------------


def _schema_names(node, acc):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "properties" and isinstance(v, dict):
                acc.update(v)
            if k == "enum" and isinstance(v, list):
                acc.update(str(x) for x in v)
            if k == "const":
                acc.add(str(v))
            _schema_names(v, acc)
    elif isinstance(node, list):
        for v in node:
            _schema_names(v, acc)


_PARROT = sorted(d.name for d in list_components(DEFAULT_CATALOG_ID) if not d.is_primitive)
# Components whose prose still backticks something that is not a schema prop (checked today); the other
# non-gated components already pass, but stay outside the strip gate until D18 widens it deliberately.
_NOT_IN_STEP = {"Map", "MermaidDiagram", "Report"}


@pytest.mark.parametrize(
    "name",
    [pytest.param(n, marks=pytest.mark.xfail(strict=True)) if n in _NOT_IN_STEP else n for n in _PARROT],
)
def test_instructions_props_are_in_schema(name):
    definition = next(d for d in list_components(DEFAULT_CATALOG_ID) if d.name == name)
    known: set[str] = set()
    _schema_names(definition.schema_, known)
    tokens = set(re.findall(r"`([A-Za-z_][A-Za-z0-9_]*)`", definition.instructions))
    assert tokens <= known, sorted(tokens - known)


def test_gated_components_are_in_step():
    assert STRIP_COMPONENTS.isdisjoint(_NOT_IN_STEP)
    assert STRIP_COMPONENTS <= set(_PARROT)
    assert CatalogError is not None
