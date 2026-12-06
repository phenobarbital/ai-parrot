"""FEAT-979 TASK-6158: ``InfoCard.titleStyle`` (``editorial`` | ``plain``)."""

from __future__ import annotations

import json
from pathlib import Path

from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_INSTRUCTIONS, INFOCARD_SCHEMA, InfoCardComponent
from parrot.outputs.a2ui.models import Component, CreateSurface

ARTIFACT = Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"


def _hero(**extra):
    return Component.model_validate({"id": "root", "component": "InfoCard", "variant": "hero", "title": "T", **extra})


def _findings(**extra):
    return validate_components([_hero(**extra)], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)


def test_enum_in_schema():
    prop = INFOCARD_SCHEMA["properties"]["titleStyle"]
    assert prop["enum"] == ["editorial", "plain"]
    assert "titleStyle" not in INFOCARD_SCHEMA["required"]


def test_enum_in_artifact():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    info_card = document["components"]["InfoCard"]
    assert info_card["properties"]["titleStyle"]["enum"] == ["editorial", "plain"]
    assert "titleStyle" not in info_card.get("required", [])


def test_valid_kept_invalid_dropped():
    assert _findings(titleStyle="plain") == []
    assert _findings(titleStyle="editorial") == []
    assert "INVALID_PROP_VALUE" in [f["code"] for f in _findings(titleStyle="serif")]


def test_omitted_is_valid():
    assert _findings() == []


def test_description_states_plain_default():
    assert "Omitted = plain under System A" in INFOCARD_SCHEMA["properties"]["titleStyle"]["description"]


def test_instructions_and_guide_name_it(enable_all_features):
    guide = build_guide()
    for text in (INFOCARD_INSTRUCTIONS, guide):
        assert "titleStyle" in text and "omitted" in text and "plain" in text
    assert "`titleStyle` 'editorial' only for a serif italic underlined source title (omitted = plain)" in guide
    assert len(guide) <= GUIDE_MAX_CHARS


def test_lower_unchanged():
    base = InfoCardComponent().lower(_hero(), {})
    styled = InfoCardComponent().lower(_hero(titleStyle="editorial"), {})
    assert repr(base) == repr(styled)


def test_envelope_validates():
    raw = dict(EXAMPLES["section_banner"]["surface"]["createSurface"])
    raw["components"] = [_hero(titleStyle="plain").model_dump(by_alias=True, exclude_none=True)]
    validate_envelope(CreateSurface.model_validate(raw), origin=ProducerOrigin.LLM, props_mode="raise")
