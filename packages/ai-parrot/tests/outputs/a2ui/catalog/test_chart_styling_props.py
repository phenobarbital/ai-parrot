"""FEAT-977 TASK-6146: Chart ``pointLabels``, ``seriesStyles`` and ``colorBy``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from parrot.models.outputs import ChartSeriesStyle, StructuredChartConfig
from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.models import Component, CreateSurface

ARTIFACT = Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"
BASE = {"type": "line", "x": "a", "y": ["b"]}


def test_schema_and_artifact_carry_the_props():
    for prop in ("pointLabels", "seriesStyles", "colorBy"):
        assert prop in CHART_SCHEMA["properties"]
    text = ARTIFACT.read_text(encoding="utf-8")
    for token in ('"pointLabels"', '"seriesStyles"', '"colorBy"', '"ChartSeriesStyle"'):
        assert token in text
    document = json.loads(text)
    assert "ChartSeriesStyle" in json.dumps(document)


def test_defaults_absent():
    cfg = StructuredChartConfig.model_validate(BASE)
    assert cfg.point_labels is None and cfg.series_styles is None and cfg.color_by is None


def test_aliases_accepted():
    cfg = StructuredChartConfig.model_validate(
        {**BASE, "pointLabels": "last", "seriesStyles": {"b": {"line": "dashed"}}, "colorBy": "category"}
    )
    assert cfg.point_labels == "last" and cfg.series_styles["b"].line == "dashed" and cfg.color_by == "category"
    assert StructuredChartConfig.model_validate({**BASE, "pointLabels": True}).point_labels is True


def test_series_style_rejects_unknown_key_and_value():
    with pytest.raises(ValidationError):
        ChartSeriesStyle.model_validate({"line": "dashed", "color": "red"})
    with pytest.raises(ValidationError):
        ChartSeriesStyle.model_validate({"line": "wavy"})
    with pytest.raises(ValidationError):
        StructuredChartConfig.model_validate({**BASE, "seriesStyles": {"b": {"width": 3}}})


def test_invalid_color_by_dropped():
    comp = Component.model_validate({"id": "root", "component": "Chart", **BASE, "data": {"path": "/d"}, "colorBy": "x"})
    findings = validate_components([comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert "INVALID_PROP_VALUE" in [f["code"] for f in findings]


def test_fixture_validates_and_is_fixture_only():
    example = EXAMPLES["chart_styling"]
    assert example["guide"] is False and example["requires"] == frozenset()
    envelope = CreateSurface.model_validate(example["surface"]["createSurface"])
    validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")
