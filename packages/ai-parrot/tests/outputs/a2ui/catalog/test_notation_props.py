"""FEAT-977 TASK-6145: notation / signDisplay on KPICard and Chart, valueFormat on Chart."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from parrot.models.outputs import StructuredChartConfig
from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.catalog.parrot.kpicard import KPICARD_SCHEMA
from parrot.outputs.a2ui.models import Component, CreateSurface

ARTIFACT = Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"

ENUMS = {
    "notation": ["full", "compact"],
    "signDisplay": ["auto", "always"],
}


def _enum(prop: dict) -> list:
    """Enum of a property, whether plain (KPICard) or Optional-wrapped by derive_schema (Chart)."""
    if "enum" in prop:
        return prop["enum"]
    return next(branch["enum"] for branch in prop["anyOf"] if "enum" in branch)


@pytest.mark.parametrize("schema", [KPICARD_SCHEMA, CHART_SCHEMA], ids=["KPICard", "Chart"])
@pytest.mark.parametrize("prop", list(ENUMS))
def test_schema_enums(schema, prop):
    assert _enum(schema["properties"][prop]) == ENUMS[prop]


def test_chart_value_format_enum():
    assert _enum(CHART_SCHEMA["properties"]["valueFormat"]) == ["number", "currency", "percent"]


def test_artifact_carries_the_props():
    text = ARTIFACT.read_text(encoding="utf-8")
    for prop in ("notation", "signDisplay", "valueFormat"):
        assert f'"{prop}"' in text


def test_structured_chart_config_accepts_aliases_and_defaults_none():
    base = {"type": "line", "x": "a", "y": ["b"]}
    plain = StructuredChartConfig.model_validate(base)
    assert plain.value_format is None and plain.notation is None and plain.sign_display is None
    cfg = StructuredChartConfig.model_validate(
        {**base, "valueFormat": "currency", "notation": "compact", "signDisplay": "always"}
    )
    assert (cfg.value_format, cfg.notation, cfg.sign_display) == ("currency", "compact", "always")


@pytest.mark.parametrize(
    ("component", "prop", "bad"),
    [
        ("KPICard", "notation", "short"),
        ("KPICard", "signDisplay", "sometimes"),
        ("Chart", "notation", "short"),
        ("Chart", "signDisplay", "sometimes"),
        ("Chart", "valueFormat", "money"),
    ],
)
def test_invalid_value_dropped(component, prop, bad):
    base = (
        {"label": "a", "value": 1}
        if component == "KPICard"
        else {"type": "line", "x": "a", "y": ["b"], "data": {"path": "/d"}}
    )
    comp = Component.model_validate({"id": "root", "component": component, **base, prop: bad})
    findings = validate_components([comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    codes = [f["code"] for f in findings]
    assert "INVALID_PROP_VALUE" in codes


def test_fixture_validates_and_is_fixture_only():
    example = EXAMPLES["compact_notation"]
    assert example["guide"] is False and example["requires"] == frozenset()
    envelope = CreateSurface.model_validate(example["surface"]["createSurface"])
    validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")
