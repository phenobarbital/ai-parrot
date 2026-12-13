"""FEAT-981: PhotoGallery schema, lowering and conformance."""

from __future__ import annotations

import jsonschema
import pytest

from parrot.outputs.a2ui.catalog import get_component
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component

ENTRY = get_component("PhotoGallery")
SCHEMA = ENTRY.definition.schema_
ROWS = [
    {"u": "https://x/1.jpg", "c": "one", "g": "A"},
    {"u": "", "c": "no-url", "g": "A"},
    {"u": None, "c": "none-url", "g": "A"},
    {"u": "https://x/2.jpg", "c": "two", "g": "A"},
    {"u": "https://x/3.jpg", "c": "three", "g": "B"},
]


def _lower(props: dict, data_model: dict):
    comp = Component.model_validate({"id": "g", "component": "PhotoGallery", **props})
    return ENTRY.component_cls().lower(comp, data_model)


def _role(node) -> str | None:
    ext = node.metadata.extensions if node.metadata else None
    return ext.root.get("parrot_role") if ext else None


def _photos(tree) -> list:
    return [c for c in tree.children if _role(c) == "photo"]


def _roles(tree) -> list:
    return [_role(c) for c in tree.children]


def test_required_fields():  # AC1
    assert set(SCHEMA["required"]) == {"data", "urlField"}
    assert ENTRY.definition.requires_actions is False


def test_lowering_order_and_url_skip():  # AC3
    tree = _lower({"title": "T", "data": {"path": "/p"}, "urlField": "u", "captionField": "c"}, {"p": ROWS})
    assert _roles(tree) == ["title", "photo", "photo", "photo"]
    urls = [p.children[0].url for p in _photos(tree)]
    assert urls == ["https://x/1.jpg", "https://x/2.jpg", "https://x/3.jpg"]
    assert _photos(tree)[0].children[0].description == "one"


def test_rows_wrapper_and_escaped_pointer():
    tree = _lower({"data": {"path": "/a~1b"}, "urlField": "u"}, {"a/b": {"rows": ROWS}})
    assert len(_photos(tree)) == 3


def test_unresolvable_binding_is_empty():
    tree = _lower({"title": "T", "data": {"path": "/missing"}, "urlField": "u"}, {})
    assert _roles(tree) == ["title", "empty"]


def test_page_size_counts_rendered_photos():
    tree = _lower({"data": {"path": "/p"}, "urlField": "u", "pageSize": 2}, {"p": ROWS})
    assert len(_photos(tree)) == 2


def test_group_headers_in_input_order():
    tree = _lower({"data": {"path": "/p"}, "urlField": "u", "groupField": "g"}, {"p": ROWS})
    assert _roles(tree) == ["group", "photo", "photo", "group", "photo"]


def test_lazy_and_concurrency_bounds():  # AC4
    base = {"data": {"path": "/p"}, "urlField": "u"}
    jsonschema.validate({**base, "lazy": "sequential", "concurrency": 6}, SCHEMA)
    for bad in ({"lazy": "eager"}, {"concurrency": 0}, {"concurrency": 7}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({**base, **bad}, SCHEMA)


def test_unknown_prop_soft_finding():  # AC2
    comp = Component.model_validate(
        {"id": "g", "component": "PhotoGallery", "data": {"path": "/p"}, "urlField": "u", "bogus": 1}
    )
    issues = validate_components(
        [comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )
    assert [i["code"] for i in issues] == ["UNKNOWN_PROP"] and issues[0]["severity"] == "soft"
