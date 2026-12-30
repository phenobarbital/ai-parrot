"""FEAT-967 — the filterbar-v2 gate: closed-state baseline, open-state contract, prose gates."""

from __future__ import annotations

import copy
from typing import Any
import json
from pathlib import Path

import jsonschema
import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.catalog import base as catalog_base
from parrot.outputs.a2ui.catalog import export, get_component, instructions_text, list_components
from parrot.outputs.a2ui.catalog._model import component_model
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.filterbar import (
    FILTERBAR_LEGACY_ITEM_SCHEMA,
    FILTERBAR_SCHEMA,
    FILTERBAR_V2_BAR_PROPS,
)
from parrot.outputs.a2ui.catalog.parrot.guide import build_guide

BASELINE = json.loads(
    (Path(__file__).resolve().parent.parent / "fixtures" / "filterbar_gate_legacy.json").read_text(encoding="utf-8")
)
_SPEC_DIR = Path(export.__file__).resolve().parent / "parrot" / "spec"
# Text inserted into an UNGATED guide line by an independent, reviewed feature. The closed-gate guide must equal
# the baseline once each insert (present exactly once) is removed, so any other change still fails this gate.
# FEAT-979: InfoCard hero ``titleStyle``.
REVIEWED_GUIDE_INSERTS: tuple[str, ...] = (
    "; `titleStyle` 'editorial' only for a serif italic underlined source title (omitted = plain)",
    # FEAT-981: PhotoGallery variant line.
    "- PhotoGallery: `data` rows, `urlField` (absolute http(s) urls); optional `analysisField`; "
    "`lazy` 'sequential' for big sets. No image urls in a DataTable.\n",
)
# Ungated guide wording REWRITTEN by an independent, reviewed feature: (live text, baseline text) pairs. Each live
# text must occur exactly once (after the inserts above are removed) and is mapped back to its baseline text, so
# the closed-gate guide still equals the baseline and any other change still fails this gate.
# FEAT-980 (page finish): shorter Rule zero / KPI / hero / Chart / Tones wording, DataTable `pageSize`/`showCount`
# and InfoCard hero `logo`.
REVIEWED_GUIDE_REWRITES: tuple[tuple[str, str], ...] = (
    (
        "Rule zero: use only the props/reactions listed here. Unknown interaction vocabulary invalidates the "
        "surface (you redo it); unknown cosmetic props are dropped.",
        "Rule zero: use only the props and reactions listed here. Unknown interaction vocabulary makes the "
        "surface invalid (you redo it); unknown cosmetic props are silently dropped.",
    ),
    ("`sub` for its count (<=80 chars)", "`sub` for the count behind it (<= 80 chars)"),
    ("`tag` if provisional.", "`tag` for provisional metrics."),
    (
        "`formats` badge/bar/threshold/heat; `pageSize` (10-1000) or `showCount` for long tables, never with "
        "`truncated`/`totalRows`.",
        "`formats` for badge/bar/threshold/heat.",
    ),
    (
        "one per page, first; with `eyebrow`, `title`, `subtitle`, `asOf`; no card frame; `logo` 'tenant' = "
        "program logo left of the title. The `default` preset header is 'plain': hero eyebrow hidden.",
        "one per page, first, with `eyebrow`, `title`, `subtitle`, `asOf`; no card frame. The `default` report "
        "preset has header 'plain', so the hero eyebrow is hidden there.",
    ),
    ("for a total of <= 5 parts", "for a total over <= 5 parts"),
    ("for rankings;", "for ranked categories;"),
    ("'split' for status shares", "'split' for status proportions"),
    ("hl: KPI only; info: callout only.", "hl on a KPI only; info on a callout only."),
)
# Components whose schema changed after the baseline through an independent, reviewed feature
# (never FilterBar/DataTable, which this gate owns). FEAT-972: KPICard ``trend``/``comparisonPeriod`` bindings.
# Each entry names exactly which schema properties changed and the text inserted into the component's
# instructions line, so any OTHER change to that component still fails this gate.
REVIEWED_MIGRATIONS: dict[str, dict[str, Any]] = {
    "KPICard": {
        # defaultPeriod: description only ("not a binding, like `trend`" no longer true)
        # FEAT-977: notation / signDisplay
        "properties": ("trend", "comparisonPeriod", "defaultPeriod", "notation", "signDisplay"),
        "instructions_inserts": (
            '; `trend` and `comparisonPeriod` may also be a `{"path": "/..."}` binding so they follow the data',
            "Number display: `notation` (full|compact: $5.46M / $193.9K) and `signDisplay` (auto|always: +$110.6K "
            "for variances). ",
        ),
    },
    # FEAT-977: Chart valueFormat / notation / signDisplay, pointLabels / seriesStyles / colorBy
    "Chart": {
        # FEAT-1091 / FEAT-985 (catalog 1.9.0): ``variant``'s description mentions 'tiles'; the model docstring
        # (the exported ``description``) now documents the Chart attributes.
        "properties": ("valueFormat", "notation", "signDisplay", "pointLabels", "seriesStyles", "colorBy", "variant"),
        "top_level": ("description",),
        "defs": ("ChartSeriesStyle",),
        "instructions_inserts": (
            "Number display: `valueFormat` (number/currency/percent), `notation` (full|compact: $5.46M, $193.9K) "
            "and `signDisplay` (auto|always: +$30.8K). ",
            "Styling: `pointLabels` (true = value on every point | 'last'), `seriesStyles` ({y column: {line: "
            "solid|dashed|dotted}}, e.g. a dashed budget line) and `colorBy` (series|category: one colour per "
            "bar). ",
        ),
    },
    # FEAT-977: InfoCard variant banner; FEAT-979: hero titleStyle; FEAT-980: hero logo
    "InfoCard": {
        "properties": ("variant", "titleStyle", "logo"),
        "instructions_inserts": (
            "`variant`='banner' is a full-width section title strip (any number per page, e.g. "
            "'Actuals as of October 2026'). ",
            "On a hero, set `titleStyle` 'editorial' only when the source's title is serif italic underlined; "
            "omitted means 'plain' (sans, upright) under System A. ",
            "On a hero, set `logo` 'tenant' to show the program's logo left of the title (never an image URL). ",
        ),
    },
    # FEAT-977: MapLayer sizeField / colorField
    "Map": {
        "properties": (),
        "top_level": ("description",),  # FEAT-985 / FEAT-1091 (1.9.0): the model docstring documents the Map attributes
        "defs": ("MapLayer",),
        "instructions_inserts": (
            "Bubbles: `sizeField` (numeric column: radius ~ sqrt(value)) and `colorField` (categorical column: one "
            "colour per value, legend drawn by the renderer). ",
        ),
    },
}


# Ungated, reviewed changes to a component this gate OWNS (FilterBar/DataTable), declared like
# REVIEWED_MIGRATIONS: only the named NEW properties and the named instructions insertions are allowed, in the
# offered schema, the instructions and the artifact entry; anything else still fails this gate.
# FEAT-980: DataTable ``pageSize`` / ``showCount`` (ungated, page finish).
REVIEWED_OWNED_MIGRATIONS: dict[str, dict[str, Any]] = {
    "DataTable": {
        "properties": ("pageSize", "showCount"),
        "instructions_inserts": (
            "For a long, fully loaded table set `pageSize` (10-1000; Show more / Show all) and/or `showCount` "
            "(always show 'Showing N of M'); never with `totalRows`/`truncated`. ",
        ),
    },
}


# Components ADDED after the baseline by an independent, reviewed feature: their entry and their own
# ``<Name>: `` instructions line are the only allowed additions. FEAT-981: PhotoGallery.
REVIEWED_NEW_COMPONENTS: tuple[str, ...] = ("PhotoGallery",)


def _strip_inserts(text: str, inserts: tuple[str, ...], label: str) -> str:
    """Remove each declared insert from ``text``; each must occur exactly once."""
    for insert in inserts:
        assert text.count(insert) == 1, (label, insert)
        text = text.replace(insert, "")
    return text


def _closed_guide_to_baseline(guide: str) -> str:
    """Undo the declared reviewed inserts and rewrites of the closed-gate guide (each exactly once)."""
    guide = _strip_inserts(guide, REVIEWED_GUIDE_INSERTS, "guide insert")
    for live, baseline in REVIEWED_GUIDE_REWRITES:
        assert guide.count(live) == 1, ("guide rewrite", live)
        guide = guide.replace(live, baseline)
    return guide


def _owned_to_baseline(name: str, offered: dict, text: str) -> tuple[dict, str]:
    """Undo a gate-owned component's declared reviewed migration in its offered schema and instructions."""
    migration = REVIEWED_OWNED_MIGRATIONS.get(name)
    if migration is None:
        return offered, text
    offered = copy.deepcopy(offered)
    for prop in migration["properties"]:
        assert prop not in BASELINE["offered_schema"][name]["properties"], f"{name}.{prop}: not new"
        assert offered["properties"].pop(prop, None) is not None, f"{name}.{prop}: stale migration entry"
    return offered, _strip_inserts(text, migration["instructions_inserts"], name)


def _offered(name: str) -> dict:
    return ix.offered_schema(name, get_component(name).definition.schema_)


def _defs() -> dict:
    return {d.name: d for d in list_components(DEFAULT_CATALOG_ID)}


def _item_validator() -> jsonschema.Draft202012Validator:
    items = _offered("FilterBar")["properties"]["filters"]["items"]
    return jsonschema.Draft202012Validator(items)


def test_filterbar_release_default():
    """Production default: the gate is open since TASK-6098."""
    assert "filterbar-v2" in ix.ENABLED_FEATURES


def test_closed_contract(filterbar_v2_disabled):
    offered = _offered("FilterBar")
    assert offered["properties"]["filters"]["items"] == FILTERBAR_LEGACY_ITEM_SCHEMA
    assert not set(FILTERBAR_V2_BAR_PROPS) & set(offered["properties"])
    columns = _offered("DataTable")["$defs"]["TableColumn"]["properties"]
    assert "dateFormat" not in columns


def test_offered_off_is_byte_identical(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset(BASELINE["enabled_features"]))
    monkeypatch.setattr(export, "PARROT_CATALOG_VERSION", BASELINE["catalog_version"])
    monkeypatch.setattr(catalog_base, "PARROT_CATALOG_VERSION", BASELINE["catalog_version"])
    defs = _defs()
    for name in ("FilterBar", "DataTable"):
        offered, text = _owned_to_baseline(name, _offered(name), instructions_text(defs[name]))
        assert offered == BASELINE["offered_schema"][name]
        assert text == BASELINE["instructions"][name]
    # the fixture is stored with sorted keys, so pin the live key order of the narrowed FilterBar separately
    assert list(_offered("FilterBar")["properties"]) == ["title", "filters"]
    assert list(_offered("FilterBar")["properties"]["filters"]["items"]["properties"]) == list(
        FILTERBAR_LEGACY_ITEM_SCHEMA["properties"]
    )
    assert _closed_guide_to_baseline(build_guide()) == BASELINE["guide"]
    artifact, lock = export.render_artifact()
    # The fixture is immutable (FEAT-967). Independent, separately reviewed migrations of OTHER components
    # are declared in REVIEWED_MIGRATIONS: those component entries are taken from the live artifact, and
    # everything else must still be byte-identical to the baseline.
    live = json.loads(artifact)
    expected = json.loads(BASELINE["artifact"])
    # the artifact's instructions embed the closed-gate guide: undo its reviewed inserts/rewrites the same way
    guide = build_guide()
    assert live["instructions"].count(guide) == 1
    live["instructions"] = live["instructions"].replace(guide, _closed_guide_to_baseline(guide))
    assert not {"FilterBar", "DataTable"} & REVIEWED_MIGRATIONS.keys()
    assert REVIEWED_OWNED_MIGRATIONS.keys() <= {"FilterBar", "DataTable"}
    migrations = {**REVIEWED_MIGRATIONS, **REVIEWED_OWNED_MIGRATIONS}
    for name, migration in migrations.items():
        assert live["components"][name] != expected["components"][name], f"{name}: stale migration entry"
        patched = copy.deepcopy(expected["components"][name])
        for prop in migration["properties"]:
            patched["properties"][prop] = live["components"][name]["properties"][prop]
        for def_name in migration.get("defs", ()):
            patched.setdefault("$defs", {})[def_name] = live["components"][name]["$defs"][def_name]
        for key in migration.get("top_level", ()):
            patched[key] = live["components"][name][key]
        assert live["components"][name] == patched, f"{name}: changed beyond its declared properties"
        expected["components"][name] = patched
    for name in REVIEWED_NEW_COMPONENTS:
        assert name not in expected["components"], f"{name}: no longer new"
        live["components"].pop(name)
        kept = [ln for ln in live["instructions"].split("\n") if not ln.startswith(f"{name}: ")]
        assert len(kept) == len(live["instructions"].split("\n")) - 1, name
        live["instructions"] = "\n".join(kept)
    # each migrated component's instructions line may differ only by its declared insertion
    live_lines = live["instructions"].split("\n")
    expected_lines = expected["instructions"].split("\n")
    assert len(live_lines) == len(expected_lines)
    for i, line in enumerate(expected_lines):
        for name, migration in migrations.items():
            if line.startswith(f"{name}: ") and live_lines[i] != line:
                stripped = live_lines[i]
                for insert in migration["instructions_inserts"]:
                    assert stripped.count(insert) == 1, (name, insert)
                    stripped = stripped.replace(insert, "")
                assert stripped == line, name
                expected_lines[i] = live_lines[i]
    expected["instructions"] = "\n".join(expected_lines)
    assert live == expected
    baseline_lock = json.loads(BASELINE["lock"])
    live_lock = json.loads(lock)
    assert live_lock["version"] == baseline_lock["version"]
    if not REVIEWED_MIGRATIONS:
        assert lock == BASELINE["lock"]


def test_release_artifact_matches_enabled_features():
    artifact, lock = export.render_artifact()
    assert artifact == (_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8")
    assert lock == (_SPEC_DIR / "version.lock").read_text(encoding="utf-8")


def test_offered_on_contract(filterbar_v2):
    before = copy.deepcopy(FILTERBAR_SCHEMA)
    offered = _offered("FilterBar")
    props = offered["properties"]
    assert set(FILTERBAR_V2_BAR_PROPS) <= set(props)
    items = props["filters"]["items"]
    assert items["additionalProperties"] is False
    assert items["required"] == ["label"]
    assert items["properties"]["control"]["enum"] == ["chips", "select", "checkboxes", "toggle", "dateRange", "search"]
    assert len(items["allOf"]) == 5
    assert "oneOf" in items["properties"]["formats"]["additionalProperties"]
    assert FILTERBAR_SCHEMA == before
    column = _offered("DataTable")["$defs"]["TableColumn"]["properties"]
    assert column["dateFormat"]["pattern"] == ix.DATE_RECIPE_PATTERN


def test_filterbar_schema_is_never_mutated_by_narrowing(filterbar_v2_disabled):
    before = copy.deepcopy(FILTERBAR_SCHEMA)
    _offered("FilterBar")
    assert FILTERBAR_SCHEMA == before


_OPTS = [{"label": "A", "value": "a"}]


@pytest.mark.parametrize(
    "item",
    [
        {"column": "c", "label": "L", "options": _OPTS},
        {"column": "c", "label": "L", "options": _OPTS, "multiple": True, "param": {"source": "s", "name": "n"}},
        {"control": "chips", "column": "c", "label": "L", "options": _OPTS},
        {"control": "select", "column": "c", "label": "L", "optionsFrom": {}, "sort": "alpha", "default": ["x"]},
        {"control": "checkboxes", "column": "c", "label": "L", "optionsFrom": {"source": "s", "column": "k"}, "counts": True},
        {"control": "toggle", "column": "c", "label": "L", "value": "yes", "default": True},
        {"control": "dateRange", "column": "d", "label": "L", "boundsFrom": {}, "default": {"from": "2026-01-01"}},
        {"control": "dateRange", "column": "d", "label": "L", "param": {"source": "s", "from": "a", "to": "b"}},
        {"control": "search", "id": "q", "label": "L", "columns": ["a"], "targets": ["t"], "placeholder": "p",
         "formats": {"a": {"date": "M/D/YYYY"}, "b": {"display": {"type": "number", "ratioInUnitRange": True}}}},
    ],
)
def test_item_shapes_valid(filterbar_v2, item):
    _item_validator().validate(item)


@pytest.mark.parametrize(
    "item",
    [
        {"label": "L", "column": "c"},  # legacy without options
        {"column": "c", "label": "L", "options": _OPTS, "sort": "alpha"},  # legacy + v2 key
        {"column": "c", "label": "L", "options": _OPTS, "param": {"source": "s", "name": "n", "from": "a"}},
        {"control": "chips", "column": "c", "label": "L"},  # neither options nor optionsFrom
        {"control": "chips", "column": "c", "label": "L", "options": _OPTS, "optionsFrom": {}},  # both
        {"control": "chips", "column": "c", "label": "L", "options": _OPTS, "value": "v"},
        {"control": "chips", "column": "c", "label": "L", "options": _OPTS, "default": "x"},
        {"control": "chips", "column": "c", "label": "L", "options": _OPTS, "param": {"source": "s"}},
        {"control": "toggle", "column": "c", "label": "L"},  # no value
        {"control": "toggle", "column": "c", "label": "L", "value": "v", "options": _OPTS},
        {"control": "toggle", "column": "c", "label": "L", "value": "v", "default": "yes"},
        {"control": "dateRange", "column": "d", "label": "L", "options": _OPTS},
        {"control": "dateRange", "column": "d", "label": "L", "param": {"source": "s", "name": "n", "from": "a", "to": "b"}},
        {"control": "dateRange", "column": "d", "label": "L", "param": {"source": "s", "name": "n"}},
        {"control": "dateRange", "column": "d", "label": "L", "default": {"from": "01/02/2026"}},
        {"control": "search", "label": "L", "columns": ["a"]},  # no id
        {"control": "search", "id": "q", "label": "L", "columns": []},
        {"control": "search", "id": "q", "label": "L", "columns": ["a"], "column": "c"},
        {"control": "search", "id": "q", "label": "L", "columns": ["a"], "formats": {"a": {"date": "bad"}}},
        {"control": "search", "id": "q", "label": "L", "columns": ["a"], "formats": {"a": {"date": "M/D", "display": {}}}},
        {"control": "bogus", "column": "c", "label": "L"},
        {"control": "chips", "column": "c", "label": "L", "options": _OPTS, "nope": 1},  # additionalProperties
    ],
)
def test_item_shapes_invalid(filterbar_v2, item):
    assert list(_item_validator().iter_errors(item)), item


def test_format_recipe_union():
    validator = jsonschema.Draft202012Validator(ix.FORMAT_RECIPE_SCHEMA)
    for good in (
        {"date": "M/D/YYYY"},
        {"date": "DD-MMM-YY"},
        {"date": "YYYY"},
        {"display": {}},
        {"display": {"type": "number", "format": "0.0", "ratioInUnitRange": True}},
    ):
        validator.validate(good)
    for bad in (
        {},
        {"date": "yyyy"},
        {"date": "M////D"},
        {"date": "YYYYMM"},
        {"date": "M/D", "display": {}},
        {"display": {"unknown": 1}},
        {"display": {"ratioInUnitRange": "yes"}},
        {"other": 1},
    ):
        assert list(validator.iter_errors(bad)), bad


def test_instructions_follow_gate(monkeypatch):
    defs = _defs()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())  # explicit closed state
    for name in ("FilterBar", "DataTable"):
        text = instructions_text(defs[name])
        migration = REVIEWED_OWNED_MIGRATIONS.get(name, {})
        assert _strip_inserts(text, migration.get("instructions_inserts", ()), name) == BASELINE["instructions"][name]
        assert "⟦" not in text and "⟧" not in text
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"filterbar-v2"}))
    fb = instructions_text(defs["FilterBar"])
    assert fb.startswith(BASELINE["instructions"]["FilterBar"])
    assert "control" in fb and "optionsFrom" in fb and "boundsFrom" in fb
    assert "dateFormat" in instructions_text(defs["DataTable"])
    assert "⟦" not in fb


def test_numbered_prose_gates(monkeypatch):
    text = "x⟦filterbar-v2|A⟧⟦!filterbar-v2|B⟧y"
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    assert ix.render_instructions(text) == "xBy"
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"filterbar-v2"}))
    assert ix.render_instructions(text) == "xAy"
    assert ix.render_instructions("⟦*|any⟧⟦!*|none⟧") == "any"
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    assert ix.render_instructions("⟦*|any⟧⟦!*|none⟧") == "none"
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    assert ix.render_instructions("⟦cross-filter|c⟧⟦!cross-filter|n⟧") == "c"


def test_component_model_builds_under_flag(filterbar_v2, monkeypatch):
    assert component_model("FilterBar") is not None
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {"filterbar-v2"})
    assert component_model("FilterBar") is not None


# --- TASK-6089: lowering metadata ---------------------------------------------------------------------------
from parrot.outputs.a2ui.models import Component  # noqa: E402


def _lower(**props):
    comp = Component.model_validate({"id": "fb", "component": "FilterBar", **props})
    return get_component("FilterBar").component_cls().lower(comp, {})


def _ext(node) -> dict:
    return node.metadata.extensions.root


def test_lowering_legacy_unchanged_and_control_extension():
    one = [{"label": "A", "value": "a"}]
    # (1) legacy bar: no new keys, single option pre-selected
    tree = _lower(filters=[{"column": "c", "label": "L", "options": one}])
    assert _ext(tree) == {"parrot_variant": "filter-bar"}
    child = tree.children[0]
    assert child.value == ["a"]
    assert set(_ext(child)) == {"parrot_role", "parrot_filter_column"}
    # (2) explicit select with literal options starts unconstrained even with one option
    child = _lower(filters=[{"control": "select", "column": "c", "label": "L", "options": one}]).children[0]
    assert _ext(child)["parrot_filter_control"] == "select"
    assert child.value == []
    assert _ext(child)["parrot_filter_descriptor"]["options"] == one
    # (3) optionsFrom {} survives and is distinguishable from options []
    derived = _lower(filters=[{"control": "chips", "column": "c", "label": "L", "optionsFrom": {}}]).children[0]
    literal = _lower(filters=[{"control": "chips", "column": "c", "label": "L", "options": []}]).children[0]
    assert derived.options == [] and literal.options == []
    assert _ext(derived)["parrot_filter_descriptor"]["optionsFrom"] == {}
    assert "optionsFrom" not in _ext(literal)["parrot_filter_descriptor"]
    # legacy filter opted in via optionsFrom keeps the legacy pre-select rule and the descriptor
    keyless = _lower(filters=[{"column": "c", "label": "L", "options": one, "optionsFrom": {}}]).children[0]
    assert keyless.value == ["a"] and "parrot_filter_control" not in _ext(keyless)
    assert _ext(keyless)["parrot_filter_descriptor"]["optionsFrom"] == {}
    # (4) toggle: one option, unselected unless default is True
    off = _lower(filters=[{"control": "toggle", "column": "c", "label": "T", "value": "y"}]).children[0]
    assert off.options == [{"label": "T", "value": "y"}] and off.value == []
    on = _lower(filters=[{"control": "toggle", "column": "c", "label": "T", "value": "y", "default": True}]).children[0]
    assert on.value == ["y"]
    # (5) bar props only for opted-in bars; summary alone never opts in
    assert _ext(_lower(filters=[], targets=[]))["parrot_filterbar_props"] == {"targets": []}
    assert "parrot_filterbar_props" not in _ext(_lower(filters=[{"column": "c", "label": "L", "options": one}], summary=False))
    full = _lower(filters=[{"control": "chips", "column": "c", "label": "L", "options": one}], summary=False, cascade=True)
    assert _ext(full)["parrot_filterbar_props"] == {"cascade": True, "summary": False}
    # (6) deep copy: mutating the input afterwards does not change the lowered metadata
    src = {"control": "chips", "column": "c", "label": "L", "options": [{"label": "A", "value": "a"}], "default": ["a"]}
    node = _lower(filters=[src], targets=["t"])
    src["default"].append("b")
    comp = Component.model_validate({"id": "fb", "component": "FilterBar", "filters": [src], "targets": ["t"]})
    lowered = get_component("FilterBar").component_cls().lower(comp, {})
    comp.model_extra["filters"][0]["default"].append("z")
    assert _ext(lowered.children[0])["parrot_filter_descriptor"]["default"] == ["a", "b"]
    assert _ext(node.children[0])["parrot_filter_descriptor"]["default"] == ["a"]
