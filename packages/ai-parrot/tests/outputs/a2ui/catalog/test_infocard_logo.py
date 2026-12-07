"""FEAT-980 TASK-6184: ``InfoCard.logo`` (``tenant`` | ``none``)."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_INSTRUCTIONS, INFOCARD_SCHEMA, InfoCardComponent
from parrot.outputs.a2ui.models import Component


def _hero(**extra):
    return Component.model_validate({"id": "root", "component": "InfoCard", "variant": "hero", "title": "T", **extra})


def _codes(**extra):
    found = validate_components([_hero(**extra)], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    return [f["code"] for f in found]


def test_enum_in_schema():
    prop = INFOCARD_SCHEMA["properties"]["logo"]
    assert prop["enum"] == ["tenant", "none"]
    assert "logo" not in INFOCARD_SCHEMA["required"]


def test_tenant_and_none_valid_url_rejected():
    assert _codes(logo="tenant") == []
    assert _codes(logo="none") == []
    assert "INVALID_PROP_VALUE" in _codes(logo="https://cdn.example.com/logo.png")


def test_omitted_is_valid():
    assert _codes() == []


def test_description_and_instructions():
    assert "Never a URL" in INFOCARD_SCHEMA["properties"]["logo"]["description"]
    assert "`logo` 'tenant'" in INFOCARD_INSTRUCTIONS
    assert "never an image URL" in INFOCARD_INSTRUCTIONS
    assert INFOCARD_INSTRUCTIONS.endswith("Display-only.")


def test_lower_unchanged():
    lower = InfoCardComponent().lower
    assert lower(_hero(), {}).model_dump() == lower(_hero(logo="tenant"), {}).model_dump()
