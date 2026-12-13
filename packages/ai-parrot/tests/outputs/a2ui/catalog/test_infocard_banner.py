"""FEAT-977 TASK-6147: ``InfoCard.variant: "banner"``."""

from __future__ import annotations

from pathlib import Path

from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_INSTRUCTIONS, INFOCARD_SCHEMA, InfoCardComponent
from parrot.outputs.a2ui.models import Component, CreateSurface

ARTIFACT = Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"


def _findings(variant):
    comp = Component.model_validate({"id": "root", "component": "InfoCard", "title": "T", "variant": variant})
    return validate_components([comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)


def test_enum_in_schema_and_artifact():
    assert INFOCARD_SCHEMA["properties"]["variant"]["enum"] == ["default", "hero", "banner"]
    assert '"banner"' in ARTIFACT.read_text(encoding="utf-8")


def test_banner_kept_unknown_dropped():
    assert _findings("banner") == []
    assert "INVALID_PROP_VALUE" in [f["code"] for f in _findings("ribbon")]


def test_instructions_name_banner():
    assert "banner" in INFOCARD_INSTRUCTIONS


def test_lower_banner_produces_basic_tree():
    comp = Component.model_validate(
        {"id": "b", "component": "InfoCard", "variant": "banner", "title": "Actuals as of October 2026"}
    )
    tree = InfoCardComponent().lower(comp, {})
    assert tree is not None and "Actuals as of October 2026" in repr(tree)


def test_fixture_validates_and_is_fixture_only():
    example = EXAMPLES["section_banner"]
    assert example["guide"] is False and example["requires"] == frozenset()
    envelope = CreateSurface.model_validate(example["surface"]["createSurface"])
    validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")
