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


def test_default_guide_prints_three_level_example_within_budget():
    g = build_guide()
    assert "nested_grouped_table_3" in g and len(g) <= GUIDE_MAX_CHARS


def test_closed_gate_has_no_interaction_section(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())  # explicit closed state (production opens filterbar-v2)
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
        assert (name in g) == (example["requires"] <= {"cross-filter"} and example.get("guide", True)), name


def test_enabled_argument_overrides_global(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())  # explicit closed state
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


def test_deferred_examples_fail_while_gate_closed(phase1):
    with pytest.raises(Exception):
        _validate("modal_chain")
    with pytest.raises(Exception):
        _validate("chart_drill")


def test_modal_chain_validates_under_the_released_gate():
    # The overlays gate is open since the navigator-svelte overlay chain shipped (FEAT-1083, #2484).
    _validate("modal_chain")


def test_prose_names_each_prop_per_component():
    _prose_names_each_prop_per_component(
        {
            "KPICard": ["sub", "tone", "thresholds", "tag", "target", "notation", "signDisplay"],
            "InfoCard": ["variant", "eyebrow", "asOf", "asOfLabel"],
            "DataTable": ["variant", "groupBy", "measures", "pivot", "formats", "title"],
            "Chart": ["centerText", "endLabels", "rank", "thresholds", "variant", "limit", "valueFormat", "notation", "signDisplay", "pointLabels", "seriesStyles", "colorBy"],
        }
    )


def test_interaction_prose_per_component_under_phase1(phase1):
    _prose_names_each_prop_per_component(
        {
            "KPICard": ["aggregate", "interactions", "kpiClick"],
            "DataTable": ["interactions", "rowClick"],
            "Chart": ["interactions", "pointClick", "blankClick"],
        }
    )


def _prose_names_each_prop_per_component(expected):
    """Every System A prop is a backticked token of its component's rendered INSTRUCTIONS (per phase)."""
    from parrot.outputs.a2ui.catalog import get_component, instructions_text

    for component, props in expected.items():
        text = instructions_text(get_component(component, DEFAULT_CATALOG_ID).definition)
        tokens = set(re.findall(r"`([A-Za-z_][A-Za-z0-9_]*)`", text))
        assert set(props) <= tokens, (component, set(props) - tokens)


# --------------------------------------------------------------------------- measure_first_shot (TASK-5977)


def _measure_first_shot():
    import importlib.util
    from pathlib import Path

    root = next(p for p in Path(__file__).resolve().parents if (p / "scripts/a2ui/measure_first_shot.py").is_file())
    spec = importlib.util.spec_from_file_location("measure_first_shot", root / "scripts/a2ui/measure_first_shot.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_measure_first_shot_dry_run(capsys, monkeypatch):
    import json

    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset())  # main() rebinds it; monkeypatch restores
    module = _measure_first_shot()
    try:
        assert module.main(["--dry-run"]) == 0
    finally:
        clear_model_cache()
    report = json.loads(capsys.readouterr().out)
    for field in (
        "provider_model", "candidate_commit", "enabled_flags", "prompt_set_hash", "prompts", "intents", "overall", "interaction"
    ):
        assert field in report
    assert report["enabled_flags"] == ["cross-filter"] and report["dry_run"] is True
    assert report["interaction"]["denominator"] > 0
    assert 0 < report["overall"]["attempt1_rate"] <= report["overall"]["within3_rate"] == 1.0
    assert set(report["intents"]) == {"cross_filter", "nested_grouped_table", "kpi_aggregate"}  # candidate phase only


def test_measure_first_shot_rejects_a_set_without_interaction_prompts(capsys, monkeypatch):
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset())
    module = _measure_first_shot()
    try:
        assert module.main(["--dry-run", "--features", ""]) != 0
        assert module.main(["--dry-run", "--features", "nested-grouping"]) != 0
    finally:
        clear_model_cache()
    assert "INVALID" in capsys.readouterr().err


def test_measure_first_shot_filters_by_candidate_phase_and_hashes_the_prompt_set():
    module = _measure_first_shot()
    phase1 = module.prompt_set(frozenset({"cross-filter"}))
    everything = module.prompt_set(frozenset({"cross-filter", "overlays", "drill"}))
    assert {n for n, _ in phase1} == {"cross_filter", "nested_grouped_table", "kpi_aggregate"}
    assert len(everything) > len(phase1)
    assert module.prompt_set_hash(phase1) == module.prompt_set_hash(list(reversed(phase1)))
    assert module.prompt_set_hash(phase1) != module.prompt_set_hash(everything)


def test_measure_first_shot_counts_a_truncated_response_as_a_failed_prompt(monkeypatch):
    """A provider truncation (max_tokens) is a failed prompt in the report, never an aborted run."""
    import asyncio

    from parrot.exceptions import TruncatedResponseError
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    module = _measure_first_shot()
    stub = module._StubClient()
    truncate = module.INTENTS["kpi_aggregate"]["phrasings"][0]
    real_ask = stub.ask

    async def ask(prompt, **kwargs):
        if truncate in prompt:
            raise TruncatedResponseError("truncated by the provider (finish_reason='max_tokens')")
        return await real_ask(prompt, **kwargs)

    stub.ask = ask
    try:
        report = asyncio.run(module.run(stub, frozenset({"cross-filter"})))
    finally:
        clear_model_cache()
    kpi = report["intents"]["kpi_aggregate"]
    assert kpi["prompts"] == 5 and kpi["truncated"] == 1 and kpi["degraded"] == 1
    assert kpi["within3"] == 4  # the other four phrasings still ran
    assert report["overall"]["truncated"] == 1
    assert report["prompts"] == sum(r["prompts"] for r in report["intents"].values())


def test_candidate_commit_uses_the_repo_root_and_flags_a_dirty_tree(tmp_path, monkeypatch):
    import subprocess

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
            capture_output=True, text=True, check=True,
        ).stdout.strip()

    git("init", "-q")
    (tmp_path / "f").write_text("a", encoding="utf-8")
    git("add", "f")
    git("commit", "-q", "-m", "c")
    head = git("rev-parse", "HEAD")
    module = _measure_first_shot()
    elsewhere = tmp_path.parent  # the cwd is NOT the repo: the old code would name another (or no) repository
    monkeypatch.chdir(elsewhere)
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    assert module._candidate_commit() == head
    (tmp_path / "f").write_text("b", encoding="utf-8")
    assert module._candidate_commit() == f"{head}-dirty"


# --- FEAT-967 TASK-6093 ---------------------------------------------------------------------------------
# FEAT-1078 section 2 golden FilterBar, copied from the spec (sdd/specs/a2ui-filterbar-catalog-gate.spec.md §4),
# not from EXAMPLES.
FEAT_1078_GOLDEN = {
    "id": "fb",
    "component": "FilterBar",
    "cascade": True,
    "filters": [
        {"control": "select", "column": "region", "label": "Region", "optionsFrom": {"source": "visits"}},
        {
            "control": "select",
            "column": "fiscal_month",
            "label": "Fiscal month",
            "optionsFrom": {"source": "visits"},
            "sort": "chronological",
            "default": ["last"],
            "multiple": False,
        },
        {
            "control": "checkboxes",
            "column": "gtw",
            "label": "GTW",
            "options": [{"label": "Yes", "value": "Yes"}, {"label": "No", "value": "No"}],
        },
        {"control": "toggle", "column": "status", "label": "Active only", "value": "Active"},
        {
            "control": "dateRange",
            "column": "termination_date",
            "label": "Termination date",
            "boundsFrom": {"source": "visits"},
        },
        {
            "control": "search",
            "id": "terms",
            "columns": ["employee", "market", "reason", "termination_date"],
            "label": "Search",
            "targets": ["terms_table"],
            "formats": {"termination_date": {"date": "M/D/YYYY"}},
        },
    ],
}


def test_filterbar_line_follows_gate(filterbar_v2_disabled):
    assert "- FilterBar:" not in build_guide()
    assert "filterbar_derived" not in build_guide()
    on = build_guide(frozenset({"filterbar-v2"}))
    assert "- FilterBar:" in on and "optionsFrom" in on and "filterbar_derived" in on


def test_guide_budget_with_filterbar(enable_all_features):
    assert len(build_guide()) <= GUIDE_MAX_CHARS
    assert len(build_guide(frozenset({"filterbar-v2"}))) <= GUIDE_MAX_CHARS


def test_filterbar_golden_matches_feat_1078():
    comps = EXAMPLES["filterbar_derived"]["surface"]["createSurface"]["components"]
    assert next(c for c in comps if c["component"] == "FilterBar") == FEAT_1078_GOLDEN


def test_filterbar_example_fails_while_gate_closed(filterbar_v2_disabled):
    with pytest.raises(Exception):
        _validate("filterbar_derived")


def test_fixture_only_example_never_printed(monkeypatch, enable_all_features):
    monkeypatch.setitem(EXAMPLES, "zz_fixture", {**EXAMPLES["nested_grouped_table"], "guide": False})
    all_gates = frozenset().union(*(e["requires"] for e in EXAMPLES.values()))
    for features in (frozenset(), all_gates):
        assert "zz_fixture" not in build_guide(features)
    _validate("zz_fixture")  # still validated like any other example


def test_photogallery_line_in_every_phase():
    all_gates = frozenset().union(*(e["requires"] for e in EXAMPLES.values()))
    for features in (frozenset(), frozenset({"cross-filter"}), all_gates):
        assert "- PhotoGallery:" in build_guide(features)


def test_photogallery_example_validates_and_is_fixture_only():
    _validate("photo_gallery")
    assert "photo_gallery" not in build_guide()


def test_guide_budget_for_all_example_gates():
    all_gates = frozenset().union(*(e["requires"] for e in EXAMPLES.values()))
    assert len(build_guide(all_gates)) <= GUIDE_MAX_CHARS


# --- FEAT-983 TASK-6179: drill / tabs / selection gated sections ---------------------------------------------------


def test_gated_sections_drill_tabs_selection(monkeypatch):
    base = ix.ENABLED_FEATURES - {"drill", "tabs", "selection"}
    monkeypatch.setattr(ix, "ENABLED_FEATURES", base)
    closed = build_guide()
    for hidden in ("`drillInto`", "`selectTab`", "`select`", "chart_drill", "/$selection/"):
        assert hidden not in closed
    assert "Not available yet: drill, tabs, selection" in closed
    monkeypatch.setattr(ix, "ENABLED_FEATURES", base | {"drill"})
    guide = build_guide()
    assert "`drillInto`" in guide and "chart_drill" in guide and "`selectTab`" not in guide and "`select`" not in guide
    monkeypatch.setattr(ix, "ENABLED_FEATURES", base | {"tabs"})
    guide = build_guide()
    assert "`selectTab`" in guide and "`drillInto`" not in guide and "`select`" not in guide
    monkeypatch.setattr(ix, "ENABLED_FEATURES", base | {"selection"})
    guide = build_guide()
    assert "`select` {scope, key, context?}" in guide and "`selectTab`" not in guide and "`drillInto`" not in guide


def test_chart_instructions_drill_prose_is_gated(monkeypatch):
    from parrot.outputs.a2ui.catalog.parrot._interactions import render_instructions
    from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS

    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {"drill"})
    assert "`drill`" not in render_instructions(CHART_INSTRUCTIONS)
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"drill"})
    assert "levels[0] must equal `x`" in render_instructions(CHART_INSTRUCTIONS)


@pytest.mark.parametrize("name", ["tabs_detail", "select_detail"])
def test_new_examples_are_fixture_only_and_validate(name, enable_all_features):
    # Not printed: the all-features guide has ~0 chars of headroom under GUIDE_MAX_CHARS (see TASK-6179 note).
    assert EXAMPLES[name]["guide"] is False and name not in build_guide()
    _validate(name)
