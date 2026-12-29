"""Section gating, conformance and lowering by reference."""

import jsonschema
import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import BasicNode, DEFAULT_CATALOG_ID, ProducerOrigin, to_components
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.chart import ChartComponent
from parrot.outputs.a2ui.catalog.parrot.datatable import DataTableComponent
from parrot.outputs.a2ui.catalog.parrot.kpicard import KPICardComponent
from parrot.outputs.a2ui.catalog.parrot.section import SECTION_SCHEMA, SectionComponent
from parrot.outputs.a2ui.models import Component


@pytest.fixture
def gate_closed(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {"section-cards", "head-icon", "head-meta"})
    yield
    clear_model_cache()


@pytest.fixture
def gate_open(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"section-cards", "head-icon", "head-meta"})
    yield
    clear_model_cache()


def test_section_gated_component(gate_closed):
    assert not ix.component_offered("Section")


def test_section_offered_when_open(gate_open):
    assert ix.component_offered("Section")
    assert {"icon", "meta"} <= ix.offered_schema("Section", SECTION_SCHEMA)["properties"].keys()


@pytest.mark.parametrize("count", [0, 9])
def test_children_rules(gate_open, count):
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"title": "Title", "children": [str(i) for i in range(count)]}, SECTION_SCHEMA)
    jsonschema.validate({"title": "Title", "children": ["one"]}, SECTION_SCHEMA)


def _strip(**props):
    section = Component(id="s", component="Section", title="Title", children=["child"], **props)
    result, findings = strip_unknown_props([section], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    item = result[0]
    return item if isinstance(item, dict) else item.model_dump(by_alias=True, exclude_none=True), findings


def test_section_meta_needs_source(gate_open):
    aggregate = {"column": "value", "fn": "sum"}
    item, findings = _strip(meta={"template": "{value}", "aggregate": aggregate})
    assert "meta" not in item and findings
    item, findings = _strip(meta={"template": "{value}", "aggregate": {**aggregate, "source": "child"}})
    assert item["meta"]["aggregate"]["source"] == "child" and not findings


def test_lower_references_children(gate_open):
    section = Component(id="s", component="Section", title="Title", children=["chart", "table"], icon="tabler:box")
    tree = SectionComponent().lower(section, {})
    assert tree.id == "s" and tree.metadata.extensions.root["parrot_icon"] == "tabler:box"
    components = to_components(tree)
    column = next(c for c in components if c.component == "Column")
    assert column.children[1:] == ["chart", "table"]
    assert {c.id for c in components}.isdisjoint({"chart", "table"})
    title = next(c for c in components if c.component == "Text")
    assert title.model_extra["text"] == "Title" and title.metadata.extensions.root["parrot_role"] == "title"


def test_to_components_passes_id_strings():
    components = to_components(BasicNode(component="Column", children=["a", BasicNode(component="Text", text="x")]))
    assert components[-1].children == ["a", components[0].id]
    assert all(c.id != "a" for c in components)


@pytest.mark.parametrize(
    "cls,name,props",
    [
        (ChartComponent, "Chart", {"type": "bar", "x": "k", "y": ["v"]}),
        (DataTableComponent, "DataTable", {"columns": [{"key": "a", "label": "A"}]}),
        (KPICardComponent, "KPICard", {"label": "A", "value": 1}),
    ],
)
def test_every_allowed_child_lowers_with_its_id(gate_open, cls, name, props):
    tree = cls().lower(Component(id="child", component=name, **props), {})
    assert tree.id == "child"
    assert to_components(tree)[-1].id == "child"


def test_section_strip_components(gate_open):
    item, findings = _strip(unexpected="x")
    assert "unexpected" not in item and findings


def test_section_has_no_events():
    assert "Section" not in ix.EVENT_REACTIONS


def test_section_accepts_shared_props() -> None:
    """A grid-placed Section carries ``metadata`` (grid placement) and ``weight`` (band row) like any component."""
    from parrot.outputs.a2ui.catalog.parrot.section import SECTION_SCHEMA

    assert SECTION_SCHEMA.get("additionalProperties", True) is not False
