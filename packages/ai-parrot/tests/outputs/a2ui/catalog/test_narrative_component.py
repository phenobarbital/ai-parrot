"""FEAT-985 D16 — Narrative: hidden while dashboard-parity is closed; schema caps when open."""

from __future__ import annotations

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.catalog import catalog_instructions, export, get_component, validate_envelope
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, INVALID_PROP_VALUE, UNKNOWN_PROP, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.narrative import NARRATIVE_SCHEMA, NarrativeComponent
from parrot.outputs.a2ui.models import Component, CreateSurface

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
ALL_OPEN = GATES_1_8_0 | {ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY}
RELEASE_1_9_0 = ALL_OPEN | {"thermometer-targets", "category-tiles"}
RELEASE_1_10_0 = RELEASE_1_9_0 | {"section-cards", "head-icon", "head-meta", "ledger-share-total", "split-click"}


@pytest.fixture
def gates(monkeypatch):
    def _set(*features: str) -> None:
        clear_model_cache()
        monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset(features))

    yield _set
    monkeypatch.undo()
    clear_model_cache()


def _strip(**props):
    cleaned, warnings = strip_unknown_props(
        [{"id": "n", "component": "Narrative", **props}], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )
    return cleaned[0], warnings


def _codes(warnings) -> list[str]:
    return sorted(w["code"] for w in warnings)


def _surface(**props) -> CreateSurface:
    components = [{"id": "root", "component": "Narrative", **props}]
    return CreateSurface.model_validate(
        {"surfaceId": "main", "catalogId": DEFAULT_CATALOG_ID, "components": components, "dataModel": {}}
    )


def _agent(**extra):
    return {"sections": [{"label": "A", "instruction": "Explain."}], **extra}


def test_registered_but_hidden_while_closed(gates):
    assert get_component("Narrative") is not None
    for features in (GATES_1_8_0, GATES_1_8_0 | {ix.MAP_PARITY, ix.REPORT_PARITY}):
        gates(*features)
        assert "Narrative" not in export.export_catalog_definition()["components"]
        assert "Narrative: " not in catalog_instructions()
        with pytest.raises(Exception) as excinfo:
            validate_envelope(_surface(title="x"), origin=ProducerOrigin.LLM, props_mode="raise")
        assert "UNKNOWN_COMPONENT" in str(excinfo.value) or "Narrative" in str(excinfo.value)


def test_closed_artifact_is_byte_identical(gates):
    from pathlib import Path

    spec_dir = Path(ix.__file__).resolve().parent / "spec"
    gates(*RELEASE_1_10_0)  # the committed 1.10.0 artifact is the all-open render
    artifact, lock = export.render_artifact()
    assert artifact == (spec_dir / "parrot_catalog.json").read_text(encoding="utf-8")
    assert lock == (spec_dir / "version.lock").read_text(encoding="utf-8")


def test_offered_when_open(gates):
    gates(*ALL_OPEN)
    assert "Narrative" in export.export_catalog_definition()["components"]
    assert "Narrative: " in catalog_instructions()
    validate_envelope(_surface(title="x", sections=[{"heading": "H", "paragraphs": ["p"]}]),
                      origin=ProducerOrigin.LLM, props_mode="raise")


def test_narrative_schema_caps(gates):
    gates(*ALL_OPEN)
    agent_props = NARRATIVE_SCHEMA["properties"]["agent"]["properties"]
    assert not {"name", "url", "endpoint", "credentials", "agent"} & set(agent_props)
    comp, warnings = _strip(sections=[{"heading": f"H{i}"} for i in range(25)])
    assert len(comp["sections"]) == 24
    assert [w["action"] for w in warnings] == ["truncated"]
    comp, warnings = _strip(sections=[{"heading": "x" * 121}, {"heading": "ok", "bullets": ["b"] * 21},
                                      {"heading": "ok2", "paragraphs": ["y" * 2001]}, {"heading": "fine"}])
    assert [s["heading"] for s in comp["sections"]] == ["fine"]
    assert _codes(warnings) == [INVALID_PROP_VALUE] * 3
    comp, warnings = _strip(sections=[{"heading": "h", "tone": "risk"}])
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "tone" not in comp["sections"][0]
    comp, warnings = _strip(agent={"sections": [{"label": "A", "instruction": "i"}] * 13})
    assert _codes(warnings) == [INVALID_PROP_VALUE] and "agent" not in comp
    comp, warnings = _strip(agent={"sections": [{"label": "x" * 81, "instruction": "i"}]})
    assert "agent" not in comp
    comp, warnings = _strip(agent=_agent(concurrency=5, retry=3, retryDelayMs=10001, generateLabel="x" * 41,
                                         periodLabel="x" * 81, restrictions=["r"] * 5, contextFrom=["c"] * 17))
    assert _codes(warnings) == [INVALID_PROP_VALUE] * 7
    assert set(comp["agent"]) == {"sections"}
    comp, warnings = _strip(agent=_agent(concurrency=4, retry=2, generateLabel="Generate"), url="http://x")
    assert _codes(warnings) == [UNKNOWN_PROP] and comp["agent"]["concurrency"] == 4


def test_lowering_is_plain_text():
    comp = Component.model_validate({
        "id": "n", "component": "Narrative", "title": "T", "disclaimer": "D",
        "sections": [{"heading": "H1", "paragraphs": ["p1", "p2"], "bullets": ["b1"]}, {"heading": "H2"}],
    })
    tree = NarrativeComponent().lower(comp, {})
    assert tree.component == "Column"
    assert [(c.text, c.metadata.extensions.root["parrot_role"]) for c in tree.children] == [
        ("T", "title"), ("H1", "heading"), ("p1", "paragraph"), ("p2", "paragraph"), ("b1", "bullet"),
        ("H2", "heading"), ("D", "disclaimer"),
    ]
    agent_only = Component.model_validate({"id": "n", "component": "Narrative", "agent": _agent()})
    tree = NarrativeComponent().lower(agent_only, {})
    assert [c.metadata.extensions.root["parrot_role"] for c in tree.children] == ["placeholder"]


def test_narrative_nested_unknown_keys_dropped(gates):
    gates(*ALL_OPEN)
    comp, warnings = _strip(sections=[{"heading": "h", "color": "red"}, {"heading": "ok"}])
    assert [s["heading"] for s in comp["sections"]] == ["ok"] and _codes(warnings) == [INVALID_PROP_VALUE]
    comp, warnings = _strip(agent={**_agent(), "url": "http://x"})
    assert "agent" not in comp and _codes(warnings) == [INVALID_PROP_VALUE]
    comp, warnings = _strip(agent=_agent(contextFrom=[1]), sections=[{"heading": "h", "paragraphs": [5]}])
    assert comp["sections"] == [] and "contextFrom" not in comp["agent"]


def test_lowering_preserves_bindings():
    comp = Component.model_validate({
        "id": "n", "component": "Narrative", "title": {"path": "/title"},
        "sections": [{"heading": {"path": "/h"}, "paragraphs": [{"path": "/p"}]}],
    })
    tree = NarrativeComponent().lower(comp, {})
    assert [c.text for c in tree.children] == [{"path": "/title"}, {"path": "/h"}, {"path": "/p"}]
