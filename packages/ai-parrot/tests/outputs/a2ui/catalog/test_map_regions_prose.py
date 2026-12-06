"""FEAT-982 D6/G4 — Map region instructions, layer summary and the fixture example."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog import get_component, instructions_text, validate_envelope
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.guide import build_guide
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.catalog.parrot.map import MAP_INSTRUCTIONS, _layer_summary_text
from parrot.outputs.a2ui.models import CreateSurface

SENTENCE_START = "⟦map-regions|Region fill:"


def _map_text() -> str:
    return instructions_text(get_component("Map").definition)


@pytest.fixture
def map_regions(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MAP_REGIONS})
    clear_model_cache()
    yield
    monkeypatch.undo()
    clear_model_cache()


def test_closed_gate_hides_region_sentence(gates_1_7_0):
    text = _map_text()
    assert "Region fill" not in text and "⟦" not in text
    # byte-identical to the pre-change prose: the gated segment leaves "renderer). Optional" intact
    assert "legend drawn by the renderer). Optional `viewport`" in text
    assert MAP_INSTRUCTIONS.count(SENTENCE_START) == 1


def test_open_gate_shows_region_sentence(map_regions):
    text = _map_text()
    assert "Region fill: set `regions`" in text
    assert "Do not send geometry." in text
    assert "Do not send geometry. Optional `viewport`" in text


def test_layer_summary_mentions_regions():
    summary = _layer_summary_text(
        {"layer": "states", "regions": "us-states", "valueField": "claims", "colorField": "region"}
    )
    assert summary == "states | colour=region | regions=us-states | value=claims"
    assert "regions" not in _layer_summary_text({"layer": "l", "sizeField": "n"})


def test_example_validates_with_gate_open_and_is_never_printed(map_regions):
    example = EXAMPLES["map_regions_choropleth"]
    assert example["guide"] is False and example["requires"] == frozenset({"map-regions"})
    envelope = CreateSurface.model_validate(example["surface"]["createSurface"])
    validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")
    everything = frozenset(ix.FEATURE_REACTIONS) | ix.ENABLED_FEATURES
    for guide in (build_guide(), build_guide(everything)):
        assert "Claims by state" not in guide and "regionField" not in guide


def test_example_is_rejected_with_gate_closed(gates_1_7_0):
    envelope = CreateSurface.model_validate(EXAMPLES["map_regions_choropleth"]["surface"]["createSurface"])
    with pytest.raises(Exception):
        validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")
