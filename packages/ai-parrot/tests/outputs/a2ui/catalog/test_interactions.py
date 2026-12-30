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


#: The gate set parrot-catalog 1.8.0 ships (named declaration; the 1.7.0 set lives in ../conftest.py).
GATES_1_8_0 = frozenset(
    {
        "cross-filter", "filterbar-v2", "nested-grouping", "overlays",
        "ratio-subtotals", "grouped-interactions", "micro-charts", "map-regions", "drill", "tabs", "selection",
    }
)
#: parrot-catalog 1.9.0 = 1.8.0 plus the five gates opened in one export (FEAT-985 TASK-6201 + FEAT-1091 TASK-6853).
GATES_1_9_0 = GATES_1_8_0 | {"map-parity", "report-parity", "dashboard-parity", "thermometer-targets", "category-tiles"}
GATES_1_10_0 = GATES_1_9_0 | {"section-cards", "head-icon", "head-meta", "ledger-share-total", "split-click"}


def test_phase1_gate_open():
    assert ix.ENABLED_FEATURES == GATES_1_10_0
    assert ix.shipped_reactions() == {"setFilter", "clear", "select", "selectTab", "openOverlay", "back", "drillInto"}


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


def test_closed_gate_offers_no_interactions(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())  # explicit closed state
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
    monkeypatch.undo()
    assert ix.offered_schema("DataTable", src)["properties"]["groupBy"]["maxItems"] == 4  # the real gate (TASK-6150)
    assert KPICARD_SCHEMA is not None


def test_fixture_restores_state(enable_all_features):
    from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA

    assert "drill" in ix.offered_schema("Chart", CHART_SCHEMA)["properties"]
    assert ix.max_group_levels() == 4


def test_state_restored_after_fixtures():
    from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA

    assert ix.ENABLED_FEATURES == GATES_1_10_0
    assert "drill" in ix.offered_schema("Chart", CHART_SCHEMA)["properties"]  # drill opened in 1.8.0


# --- TASK-5963: export of the reaction functions -----------------------------------------------

import jsonschema  # noqa: E402

from parrot.outputs.a2ui.catalog.base import FunctionDefinition  # noqa: E402
from parrot.outputs.a2ui.catalog.basic import load_spec, schema_registry  # noqa: E402
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, function_document  # noqa: E402


class _FakeExecutor:
    def __init__(self, names):
        self._functions = [
            FunctionDefinition(name=n, catalog_id=DEFAULT_CATALOG_ID, args_schema={"type": "object"}) for n in names
        ]

    def list_functions(self):
        return self._functions


def _exported_reactions(doc):
    return set(doc["functions"]) & set(ix.DEFINED_REACTIONS)


def test_all_seven_registered_only_enabled_exported(monkeypatch):
    basic = set(load_spec("catalog")["functions"])
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())  # explicit closed state
    default = export_catalog_definition()
    assert _exported_reactions(default) == set()
    assert basic <= set(default["functions"])
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    p1 = export_catalog_definition()
    assert _exported_reactions(p1) == {"setFilter", "clear"} and basic <= set(p1["functions"])
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset(ix.FEATURE_REACTIONS))
    full = export_catalog_definition()
    assert _exported_reactions(full) == set(ix.DEFINED_REACTIONS) and basic <= set(full["functions"])
    schema = load_spec("catalog_definition")
    cls = jsonschema.validators.validator_for(schema)
    cls(schema, registry=schema_registry()).validate(full)


def test_function_document_wrapper_shared(phase1):
    doc = export_catalog_definition()["functions"]["setFilter"]
    assert doc["properties"]["call"] == {"const": "setFilter"}
    assert doc["required"] == ["call", "args"]
    assert doc["properties"]["catalogId"] == {"const": DEFAULT_CATALOG_ID}
    assert doc["additionalProperties"] is False


def _instance_ok(doc, instance):
    return jsonschema.Draft202012Validator(
        {k: v for k, v in doc.items() if k in ("type", "properties", "required", "additionalProperties")}
    ).is_valid(instance)


def test_function_call_instance_parity(phase1):
    fns = export_catalog_definition()["functions"]
    sf, cl = fns["setFilter"], fns["clear"]
    good = {"call": "setFilter", "args": {"column": "state", "values": ["TX"]}}
    assert _instance_ok(sf, good)
    assert _instance_ok(sf, {**good, "catalogId": DEFAULT_CATALOG_ID})
    assert not _instance_ok(sf, {**good, "catalogId": "https://other/v1"})
    assert not _instance_ok(sf, {"call": "setFilter"})
    assert not _instance_ok(sf, {"call": "setFilter", "args": {"column": "state"}})
    assert not _instance_ok(sf, {"call": "setFilter", "args": {"column": "s", "values": ["a"], "bogus": 1}})
    assert _instance_ok(cl, {"call": "clear"})
    assert _instance_ok(cl, {"call": "clear", "args": {}})
    assert _instance_ok(cl, {"call": "clear", "args": {"scope": "filters", "column": "x"}})
    assert not _instance_ok(cl, {"call": "clear", "args": {"scope": "selection"}})


def test_function_document_rejects_bad_activation_policy():
    with pytest.raises(ValueError):
        function_document(
            "x", {}, catalog_id="c", return_type="void", allowed_callers="rendererOrAgent",
            requires_user_activation=True,
        )


@pytest.mark.parametrize("name", list(ix.DEFINED_REACTIONS))
def test_executor_name_collision(name):
    with pytest.raises(ValueError):
        export_catalog_definition(executor=_FakeExecutor([name]))


def test_function_call_instance_parity_with_validator(phase1):
    """The exported wrapper and the conformance validator agree on every call instance (AC7)."""
    from parrot.outputs.a2ui.catalog._conformance import validate_components
    from parrot.outputs.a2ui.catalog.base import ProducerOrigin
    from parrot.outputs.a2ui.models import Component

    fns = export_catalog_definition()["functions"]
    cases = [
        ("setFilter", "pointClick", {"call": "setFilter", "args": {"column": "s", "values": ["a"]}}),
        ("setFilter", "pointClick", {"call": "setFilter", "args": {"column": "s", "values": ["a"]}, "catalogId": DEFAULT_CATALOG_ID}),
        ("setFilter", "pointClick", {"call": "setFilter", "args": {"column": "s", "values": ["a"]}, "catalogId": "https://x/v1"}),
        ("setFilter", "pointClick", {"call": "setFilter"}),
        ("setFilter", "pointClick", {"call": "setFilter", "args": {"column": "s"}}),
        ("setFilter", "pointClick", {"call": "setFilter", "args": {"column": "s", "values": ["a"], "bogus": 1}}),
        ("clear", "blankClick", {"call": "clear"}),
        ("clear", "blankClick", {"call": "clear", "args": {}}),
        ("clear", "blankClick", {"call": "clear", "args": {"scope": "selection"}}),
        ("clear", "blankClick", {"call": "clear", "args": {"nope": 1}}),
    ]
    for name, event, call in cases:
        wrapper_ok = _instance_ok(fns[name], call)
        chart = Component.model_validate(
            {"id": "c", "component": "Chart", "type": "bar", "x": "a", "y": ["b"],
             "interactions": {event: {"functionCall": call}}}
        )
        issues = validate_components([chart], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
        assert wrapper_ok == (issues == []), (call, issues)


# --- FEAT-983 TASK-6176: offered_reaction_args --------------------------------------------------------------------


def test_offered_back_args_follow_drill(gates_1_7_0, monkeypatch):
    assert "widget" not in ix.offered_reaction_args("back")["properties"]
    assert "widget" in ix.reaction_args_schema("back")["properties"]  # full contract unchanged
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"drill"})
    assert "widget" in ix.offered_reaction_args("back")["properties"]


def test_offered_clear_scope_enum_by_phase(gates_1_7_0, monkeypatch):
    assert ix.offered_reaction_args("clear")["properties"]["scope"]["enum"] == ["filters", "all"]
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"selection"})
    assert ix.offered_reaction_args("clear")["properties"]["scope"]["enum"] == ["filters", "all", "selection"]
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"drill"})
    assert ix.offered_reaction_args("clear")["properties"]["scope"]["enum"] == ["filters", "all", "selection", "drill"]
    assert ix.reaction_args_schema("clear")["properties"]["scope"]["enum"] == ["filters", "all"]
    assert ix.offered_reaction_args("setFilter") == ix.reaction_args_schema("setFilter")
