"""FEAT-950 Module 4: the agent guide is built from the phase functions; examples are the fixtures."""

from __future__ import annotations

import re

import pytest

from parrot.outputs.a2ui.catalog import catalog_header_instructions, catalog_instructions, validate_envelope
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.guide import DIAGNOSTIC_TITLE, GUIDE_MAX_CHARS, build_guide
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.models import CreateSurface

ALL_REACTIONS = set(ix.DEFINED_REACTIONS)


def _positive(guide: str) -> str:
    return guide.partition(DIAGNOSTIC_TITLE)[0]


def test_guide_budget(enable_all_features):
    assert len(build_guide()) <= GUIDE_MAX_CHARS


def test_guide_budget_in_every_phase(phase1):
    assert len(build_guide()) <= GUIDE_MAX_CHARS
    assert len(build_guide(frozenset())) <= GUIDE_MAX_CHARS


def test_closed_gate_has_no_interaction_section():
    g = build_guide()
    assert not any(name in g for name in ALL_REACTIONS)
    assert "`interactions`" not in g and DIAGNOSTIC_TITLE not in g and "`aggregate`" not in g
    assert "nested_grouped_table" in g and "cross_filter" not in g and "kpi_aggregate" not in g
    assert "<= 2 columns" in g


def test_guide_built_from_phase_functions(phase1, monkeypatch):
    g = build_guide()
    positive, _, diagnostic = g.partition(DIAGNOSTIC_TITLE)
    assert "setFilter" in positive and "clear" in positive and "openOverlay" not in positive
    assert "REACTION_NOT_YET_AVAILABLE: available reactions: setFilter, clear" in diagnostic
    assert "centerText" in positive and "donut only" in positive and "ignores it" in positive
    assert "aggregate" in positive and "hidden" in positive  # default preset hides the hero eyebrow
    for hidden in ("`select`", "`selectTab`", "`drillInto`", "`back`"):
        assert hidden not in positive
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())  # same process: no cache
    assert "setFilter" not in build_guide()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    assert "setFilter" in build_guide()


def test_all_flags_name_all_seven_and_four_levels(enable_all_features):
    g = build_guide()
    for name in ALL_REACTIONS:
        assert f"`{name}`" in _positive(g)
    assert DIAGNOSTIC_TITLE not in g  # openOverlay is shipped: nothing to diagnose
    assert "<= 4 columns" in g
    assert "modal_chain" in g and "chart_drill" in g and "nested_grouped_table_3" in g


def test_phase1_has_no_deferred_examples(phase1):
    g = build_guide()
    for name, example in EXAMPLES.items():
        assert (name in g) == (example["requires"] <= {"cross-filter"}), name


def test_enabled_argument_overrides_global():
    g = build_guide(frozenset({"cross-filter"}))
    assert "setFilter" in g and "setFilter" not in build_guide()


def test_header_wired():
    assert catalog_header_instructions(DEFAULT_CATALOG_ID) == build_guide()
    assert build_guide() in catalog_instructions(catalog_ids=[DEFAULT_CATALOG_ID])


def test_header_follows_gate(phase1):
    assert "setFilter" in catalog_header_instructions(DEFAULT_CATALOG_ID)


def _validate(example_name: str) -> None:
    surface = EXAMPLES[example_name]["surface"]
    envelope = CreateSurface.model_validate(surface["createSurface"])
    validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")


@pytest.mark.parametrize("name", ["cross_filter", "nested_grouped_table", "kpi_aggregate"])
def test_shipped_examples_validate_under_phase1(phase1, name):
    _validate(name)


@pytest.mark.parametrize("name", list(EXAMPLES))
def test_all_examples_validate_with_every_flag(enable_all_features, name):
    _validate(name)


def test_examples_are_full_create_surface_documents():
    for name, example in EXAMPLES.items():
        surface = example["surface"]
        assert surface["version"] == "v1.0", name
        create = surface["createSurface"]
        assert create["catalogId"] == DEFAULT_CATALOG_ID and create["dataModel"], name
        assert any(c["id"] == "root" for c in create["components"]), name
        assert isinstance(example["requires"], frozenset)


def test_deferred_examples_fail_while_gate_closed():
    with pytest.raises(Exception):
        _validate("modal_chain")


def test_prose_names_each_prop_per_component():
    """Every new System A prop is a backticked token of its component's INSTRUCTIONS (D18 gate)."""
    from parrot.outputs.a2ui.catalog import get_component

    expected = {
        "KPICard": ["sub", "tone", "thresholds", "tag", "target", "aggregate", "interactions"],
        "InfoCard": ["variant", "eyebrow", "asOf", "asOfLabel"],
        "DataTable": ["variant", "groupBy", "measures", "pivot", "formats", "title", "interactions"],
        "Chart": ["centerText", "endLabels", "rank", "thresholds", "variant", "limit", "interactions"],
    }
    for component, props in expected.items():
        text = get_component(component, DEFAULT_CATALOG_ID).definition.instructions
        tokens = set(re.findall(r"`([A-Za-z_][A-Za-z0-9_]*)`", text))
        assert set(props) <= tokens, (component, set(props) - tokens)
