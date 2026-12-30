"""FEAT-950 TASK-5974: committed catalog artifact, version lock and the trusted-baseline guard."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from parrot.outputs.a2ui.catalog import parrot as _register_parrot_components  # noqa: F401
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION
from parrot.outputs.a2ui.catalog.basic import load_spec, schema_registry
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, main, schema_sha256

_SPEC_REL = Path("packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec")


def _repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "scripts" / "a2ui" / "check_catalog_version.py").is_file():
            return parent
    raise AssertionError("repository root not found")


ROOT = _repo_root()
ARTIFACT = ROOT / _SPEC_REL / "parrot_catalog.json"
LOCK = ROOT / _SPEC_REL / "version.lock"


def _guard():
    spec = importlib.util.spec_from_file_location("check_catalog_version", ROOT / "scripts/a2ui/check_catalog_version.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_artifact_is_fresh():
    assert main(["--check", str(ARTIFACT)]) == 0


def test_artifact_validates_and_carries_the_version():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    schema = load_spec("catalog_definition")
    validator_cls = jsonschema.validators.validator_for(schema)
    validator_cls(schema, registry=schema_registry()).validate(document)
    assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.10.0"


def test_lock_is_consistent_with_the_artifact():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    assert lock == {"version": PARROT_CATALOG_VERSION, "schema_sha256": schema_sha256(document)}


def test_released_artifact_offers_exactly_the_open_interactions():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    # 1.8.0 opened drill, tabs and selection: every reaction function is offered.
    assert {"setFilter", "clear", "openOverlay", "back", "select", "drillInto", "selectTab"} <= set(document["functions"])
    # FEAT-983 TASK-6180: the artifact carries the OFFERED reaction args (clear.scope gains selection/drill).
    clear_scope = document["functions"]["clear"]["properties"]["args"]["properties"]["scope"]["enum"]
    assert clear_scope == ["filters", "all", "selection", "drill"]
    assert "widget" in document["functions"]["back"]["properties"]["args"]["properties"]
    for name in ("Chart", "DataTable", "KPICard", "Map"):
        assert "interactions" in document["components"][name].get("properties", {})
    table_events = document["components"]["DataTable"]["properties"]["interactions"]["properties"]
    assert {"rowClick", "cellClick"} <= set(table_events)
    map_events = document["components"]["Map"]["properties"]["interactions"]["properties"]
    assert set(map_events) == {"featureClick", "blankClick"}
    assert "aggregate" in document["components"]["KPICard"]["properties"]


def test_hash_ignores_the_title_only():
    document = export_catalog_definition()
    assert schema_sha256(document) == schema_sha256({**document, "title": "anything"})
    assert schema_sha256(document) != schema_sha256({**document, "protocolVersion": "9.9"})


def test_version_bump_tied_to_schema_hash(repo: Path):
    """Mutation test: a changed schema with a regenerated lock at the same version is rejected."""
    guard = _guard()
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    mutated = {**document, "instructions": document["instructions"] + " (changed)"}
    assert schema_sha256(mutated) != schema_sha256(document)
    lock = {"version": PARROT_CATALOG_VERSION, "schema_sha256": schema_sha256(mutated)}
    # internally consistent: the pair itself loads ...
    assert guard._load_pair(json.dumps(mutated), json.dumps(lock), where="mutated")[1] == schema_sha256(mutated)
    # ... but against a baseline holding the original pair, the unchanged version is rejected until it is bumped
    _write_pair(repo, version=PARROT_CATALOG_VERSION)
    base = _commit(repo, "baseline pair")
    _write_pair(repo, version=PARROT_CATALOG_VERSION, mutate="!")
    assert _run(repo, base) == 1
    major, minor, patch = (int(part) for part in PARROT_CATALOG_VERSION.split("."))
    _write_pair(repo, version=f"{major}.{minor}.{patch + 1}", mutate="!")  # strictly above the baseline's version
    assert _run(repo, base) == 0


def test_version_strings_must_match_in_full():
    guard = _guard()
    assert guard._version_tuple("1.1.0") == (1, 1, 0)
    with pytest.raises(guard.GuardError):
        guard._version_tuple("1.1.0\n")  # a trailing newline slipped past the old ``$`` anchor


def test_export_write_and_check_are_mutually_exclusive(tmp_path: Path):
    target = tmp_path / "parrot_catalog.json"
    with pytest.raises(SystemExit) as raised:
        main(["--write", str(target), "--check"])
    assert raised.value.code == 2
    assert not target.exists()


# --------------------------------------------------------------------------- guard on a temporary git repo


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _write_pair(repo: Path, *, version: str, mutate: str = "", lock_hash: str | None = None, title: str | None = None):
    document: dict[str, Any] = {"protocolVersion": "1.0", "catalogId": "x", "instructions": "base" + mutate}
    document["title"] = title if title is not None else f"parrot-catalog@{version}"
    lock = {"version": version, "schema_sha256": lock_hash or schema_sha256(document)}
    target = repo / _SPEC_REL
    target.mkdir(parents=True, exist_ok=True)
    (target / "parrot_catalog.json").write_text(json.dumps(document), encoding="utf-8")
    (target / "version.lock").write_text(json.dumps(lock), encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    (tmp_path / "README").write_text("x", encoding="utf-8")
    return tmp_path


def _run(repo: Path, base: str) -> int:
    return _guard().main(["--repo", str(repo), "--base-commit", base])


def test_version_guard_cli_history(repo: Path):
    guard_no_pair = _commit(repo, "no pair yet")
    _write_pair(repo, version="1.1.0")
    first = _commit(repo, "first pair")

    # bootstrap: baseline has neither file, current is consistent at 1.1.0
    assert _run(repo, guard_no_pair) == 0
    # unchanged schema, same version
    assert _run(repo, first) == 0

    # changed schema + regenerated lock at an unchanged version -> rejected
    _write_pair(repo, version="1.1.0", mutate="!")
    assert _run(repo, first) == 1
    # greater version -> passes (and a patch bump counts)
    _write_pair(repo, version="1.1.1", mutate="!")
    assert _run(repo, first) == 0
    _write_pair(repo, version="1.2.0", mutate="!")
    assert _run(repo, first) == 0
    second = _commit(repo, "bump")

    # version decrease, even with an unchanged schema
    _write_pair(repo, version="1.1.9", mutate="!")
    assert _run(repo, second) == 1
    # stale lock (hash does not match the artifact)
    _write_pair(repo, version="1.3.0", mutate="!", lock_hash="0" * 63 + "1")
    assert _run(repo, second) == 1
    # title that does not carry the lock version
    _write_pair(repo, version="1.3.0", mutate="!", title="parrot-catalog@9.9.9")
    assert _run(repo, second) == 1
    # malformed version
    _write_pair(repo, version="1.3", mutate="!")
    assert _run(repo, second) == 1
    _write_pair(repo, version="1.2.0", mutate="!")

    # bootstrap at a version other than 1.1.0 is rejected
    assert _run(repo, guard_no_pair) == 1
    # half a pair at the baseline
    (repo / _SPEC_REL / "version.lock").unlink()
    half = _commit(repo, "half pair")
    _write_pair(repo, version="1.2.0", mutate="!")
    assert _run(repo, half) == 1


@pytest.mark.parametrize("bad", ["", "0" * 40, "HEAD", "abc123", "f" * 40])
def test_guard_fails_closed_on_unusable_baseline(repo: Path, bad: str):
    _write_pair(repo, version="1.1.0")
    _commit(repo, "pair")
    assert _run(repo, bad) == 1


# --------------------------------------------------------------------------- revendor (TASK-5975)


def _revendor():
    spec = importlib.util.spec_from_file_location("revendor", ROOT / "scripts/a2ui/revendor.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_FIXTURES_REL = "src/lib/components/agents/canvas/a2ui/__fixtures__/agent-output"
_SCHEMA_REL = "src/lib/components/agents/canvas/a2ui/schema"


def test_revendor_merges_source_md(tmp_path: Path):
    mod = _revendor()
    schema = tmp_path / _SCHEMA_REL
    schema.mkdir(parents=True)
    original = "# Vendored schemas\n\nHand-written text.\n\n- keep: me\n"
    (schema / "SOURCE.md").write_text(original, encoding="utf-8")
    assert mod.main(["--target", "svelte", "--path", str(tmp_path)]) == 0
    merged = (schema / "SOURCE.md").read_text(encoding="utf-8")
    assert merged.startswith(original)
    assert merged.count(mod.BEGIN) == 1 and merged.count(mod.END) == 1
    assert f"parrot-catalog@{PARROT_CATALOG_VERSION}" in merged
    # a second run replaces the block, never duplicates it, and leaves the rest byte-for-byte
    assert mod.main(["--target", "svelte", "--path", str(tmp_path)]) == 0
    again = (schema / "SOURCE.md").read_text(encoding="utf-8")
    assert again == merged and again.count(mod.BEGIN) == 1
    # text AFTER the block survives a later merge too
    (schema / "SOURCE.md").write_text(merged + "\nTrailing notes.\n", encoding="utf-8")
    assert mod.main(["--target", "svelte", "--path", str(tmp_path)]) == 0
    assert (schema / "SOURCE.md").read_text(encoding="utf-8") == merged + "\nTrailing notes.\n"
    assert (schema / "parrot_catalog.json").read_bytes() == ARTIFACT.read_bytes()
    assert (schema / "version.lock").read_bytes() == LOCK.read_bytes()


def test_revendor_creates_source_md_when_absent(tmp_path: Path):
    mod = _revendor()
    assert mod.main(["--target", "svelte", "--path", str(tmp_path)]) == 0
    text = (tmp_path / _SCHEMA_REL / "SOURCE.md").read_text(encoding="utf-8")
    assert text.startswith(mod.BEGIN) and text.rstrip().endswith(mod.END)


def test_revendor_report_builder_honours_subdir(tmp_path: Path):
    mod = _revendor()
    assert mod.main(["--target", "report-builder", "--path", str(tmp_path), "--subdir", "feat-034/a2ui"]) == 0
    base = tmp_path / "feat-034/a2ui"
    assert (base / "parrot_catalog.json").is_file() and (base / "version.lock").is_file()
    assert (base / "__fixtures__/agent-output/valid/cross_filter.json").is_file()
    assert not (base / "__fixtures__/agent-output/interactions-agent-authored.json").exists()
    with pytest.raises(SystemExit):
        mod.main(["--target", "report-builder", "--path", str(tmp_path)])


def test_revendor_shared_golden(tmp_path: Path):
    mod = _revendor()
    assert mod.main(["--target", "svelte", "--path", str(tmp_path)]) == 0
    d = tmp_path / _FIXTURES_REL
    assert (d / "interactions-agent-authored.json").read_bytes() == (d / "valid/cross_filter.json").read_bytes()


def test_revendor_expected_json_shape_and_fixtures_equal_the_dicts(tmp_path: Path):
    from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES

    mod = _revendor()
    assert mod.main(["--target", "svelte", "--path", str(tmp_path)]) == 0
    d = tmp_path / _FIXTURES_REL
    expected = json.loads((d / "expected.json").read_text(encoding="utf-8"))
    assert set(expected["valid"]) >= set(EXAMPLES)
    for name, entry in expected["valid"].items():
        assert set(entry) == {"requires", "degrades"}
        assert (d / "valid" / f"{name}.json").is_file()
        if name not in EXAMPLES:
            continue  # hand-written fixture (system_a_page)
        assert entry["requires"] == sorted(EXAMPLES[name]["requires"])
        assert json.loads((d / "valid" / f"{name}.json").read_text(encoding="utf-8")) == EXAMPLES[name]["surface"]
    assert expected["valid"]["cross_filter"]["degrades"] == {"phase1": 0}
    assert expected["valid"]["modal_chain"]["degrades"] == {}
    assert (d / "lowered").is_dir()


def test_render_fixtures_preserves_the_invalid_entries(tmp_path: Path):
    mod = _revendor()
    (tmp_path / "expected.json").write_text(json.dumps({"invalid": {"x": {"codes": ["A"]}}}), encoding="utf-8")
    mod.render_fixtures(tmp_path)
    expected = json.loads((tmp_path / "expected.json").read_text(encoding="utf-8"))
    assert expected["invalid"] == {"x": {"codes": ["A"]}} and "valid" in expected


def test_render_fixtures_flag_writes_into_the_repo_fixture_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _revendor()
    monkeypatch.setattr(mod, "FIXTURES_DIR", tmp_path / "agent_output")
    target = tmp_path / "checkout"
    target.mkdir()
    assert mod.main(["--target", "svelte", "--path", str(target), "--render-fixtures"]) == 0
    assert (tmp_path / "agent_output/valid/cross_filter.json").is_file()
    assert (tmp_path / "agent_output/expected.json").is_file()


def test_revendor_rejects_a_subdir_outside_the_target(tmp_path: Path):
    mod = _revendor()
    with pytest.raises(SystemExit):
        mod.main(["--target", "report-builder", "--path", str(tmp_path), "--subdir", "../escape"])


def test_revendor_rendered_fixtures_win_over_stale_repo_copies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES

    mod = _revendor()
    stale_dir = tmp_path / "agent_output"
    (stale_dir / "valid").mkdir(parents=True)
    (stale_dir / "valid" / "cross_filter.json").write_text('{"stale": true}', encoding="utf-8")
    (stale_dir / "valid" / "hand_written.json").write_text('{"keep": true}', encoding="utf-8")
    (stale_dir / "expected.json").write_text(
        json.dumps({"valid": {"cross_filter": {"requires": ["stale"], "degrades": {}}, "hand_written": {}}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "FIXTURES_DIR", stale_dir)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    mod.revendor("svelte", checkout)
    d = checkout / _FIXTURES_REL
    assert json.loads((d / "valid/cross_filter.json").read_text(encoding="utf-8")) == EXAMPLES["cross_filter"]["surface"]
    assert (d / "valid/hand_written.json").read_text(encoding="utf-8") == '{"keep": true}'
    expected = json.loads((d / "expected.json").read_text(encoding="utf-8"))
    assert expected["valid"]["cross_filter"]["requires"] == sorted(EXAMPLES["cross_filter"]["requires"])
    assert "hand_written" in expected["valid"]


def _snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_revendor_filterbar_golden(tmp_path: Path):
    mod = _revendor()
    golden_path = tmp_path / mod.SVELTE_FILTERBAR_GOLDEN[1]
    # (1) written, equal to the golden
    mod.revendor("svelte", tmp_path)
    assert json.loads(golden_path.read_text(encoding="utf-8")) == mod.filterbar_golden()
    # (2) an existing equal file is accepted
    mod.revendor("svelte", tmp_path)
    assert json.loads(golden_path.read_text(encoding="utf-8")) == mod.filterbar_golden()
    # (3) a different existing file is refused and nothing in the tree changes
    golden_path.write_text(json.dumps({"id": "fb", "component": "FilterBar", "filters": []}), encoding="utf-8")
    before = _snapshot(tmp_path)
    with pytest.raises(SystemExit) as exc_info:
        mod.revendor("svelte", tmp_path)
    assert exc_info.value.code == 1
    assert _snapshot(tmp_path) == before
    # (4) report-builder vendors the example with the other fixtures and writes no svelte golden
    rb = tmp_path / "rbroot"
    rb.mkdir()
    mod.revendor("report-builder", rb, "rb")
    assert (rb / "rb" / "__fixtures__" / "agent-output" / "valid" / "filterbar_derived.json").is_file()
    assert not list(rb.rglob("filterbar-derived.json"))


def test_revendor_accepts_the_svelte_wrapper_and_the_bare_golden(tmp_path: Path):
    """Svelte keeps the golden as ``{bar, dataModel}``; the bare component is also accepted. Neither is rewritten wrongly."""
    mod = _revendor()
    golden_path = tmp_path / mod.SVELTE_FILTERBAR_GOLDEN[1]
    golden_path.parent.mkdir(parents=True)
    # wrapper form: accepted, file left byte-for-byte (dataModel preserved)
    wrapper = json.dumps({"bar": mod.filterbar_golden(), "dataModel": {"data": {"visits": []}}}, indent=2) + "\n"
    golden_path.write_text(wrapper, encoding="utf-8")
    mod.revendor("svelte", tmp_path)
    assert golden_path.read_text(encoding="utf-8") == wrapper
    # bare form: accepted
    golden_path.write_text(json.dumps(mod.filterbar_golden()), encoding="utf-8")
    mod.revendor("svelte", tmp_path)
    assert json.loads(golden_path.read_text(encoding="utf-8")) == mod.filterbar_golden()
    # a wrapper whose bar differs is refused and nothing changes
    golden_path.write_text(json.dumps({"bar": {"component": "FilterBar", "filters": []}, "dataModel": {}}), encoding="utf-8")
    before = _snapshot(tmp_path)
    with pytest.raises(SystemExit) as exc_info:
        mod.revendor("svelte", tmp_path)
    assert exc_info.value.code == 1
    assert _snapshot(tmp_path) == before


def test_artifact_carries_the_1_5_0_vocabulary():
    components = json.loads(ARTIFACT.read_text(encoding="utf-8"))["components"]

    def prop(schema, name):
        return schema["properties"][name]

    def enum_of(schema):
        return schema["enum"] if "enum" in schema else next(b["enum"] for b in schema["anyOf"] if "enum" in b)

    assert enum_of(prop(components["KPICard"], "notation")) == ["full", "compact"]
    assert enum_of(prop(components["KPICard"], "signDisplay")) == ["auto", "always"]
    chart = components["Chart"]
    assert enum_of(prop(chart, "valueFormat")) == ["number", "currency", "percent"]
    assert {"notation", "signDisplay", "pointLabels", "seriesStyles", "colorBy"} <= set(chart["properties"])
    assert "banner" in prop(components["InfoCard"], "variant")["enum"]
    layer = components["Map"]["$defs"]["MapLayer"]["properties"]
    assert {"sizeField", "colorField"} <= set(layer)
    # 1.8.0 opened `ratio-subtotals`, `grouped-interactions` and `micro-charts`: the OFFERED schema carries them.
    table = json.dumps(components["DataTable"])
    assert '"ratio"' in table and '"numerator"' in table and '"indicator"' in table
    chart_json = json.dumps(chart)
    assert all(f'"{v}"' in chart_json for v in ("minibars", "dots", "thermometer"))
    pivot_json = json.dumps(components["DataTable"]["properties"]["pivot"])
    assert '"sort"' in pivot_json and '"mutedRows"' in pivot_json


def test_single_release_opens_five_gates():
    """FEAT-985 D19 + FEAT-1091: five gates open together in one minor; the committed artifact carries them."""
    from parrot.outputs.a2ui.catalog import export
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
    from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide

    five = {ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY, ix.THERMOMETER_TARGETS, ix.CATEGORY_TILES}
    assert five <= ix.ENABLED_FEATURES
    # opened in 1.9.0; later minors keep them open
    assert tuple(map(int, PARROT_CATALOG_VERSION.split("."))) >= (1, 9, 0)
    artifact, lock = export.render_artifact()
    assert artifact == ARTIFACT.read_text(encoding="utf-8")
    assert lock == LOCK.read_text(encoding="utf-8")
    assert len(build_guide()) <= GUIDE_MAX_CHARS
    document = json.loads(artifact)
    text = json.dumps(document)
    for needle in ("categoryOrder", "aggregate", "sparkline", "compare", "Narrative", "targetField", "iconMap", '"tiles"'):
        assert needle in text, needle
    assert "categoryColors" not in text
    overlay_args = document["functions"]["openOverlay"]["properties"]["args"]["properties"]
    assert overlay_args["size"]["enum"] == ["narrow", "wide"]
    # the exported docstrings document every field the release adds (no colour values)
    chart_description = document["components"]["Chart"]["description"]
    for name in ("category_order", "neutral_values", "legend_position", "series_domain", "tone", "legend_values",
                 "target_field", "category_header", "target_strip", "icon_map", "default_icon", "total_tile"):
        assert name in chart_description, name
    map_description = document["components"]["Map"]["description"]
    for name in ("legend_placement", "base_layer_attribution", "framing"):
        assert name in map_description, name
    layer_description = document["components"]["Map"]["$defs"]["MapLayer"]["description"]
    for name in ("label", "category_order", "neutral_values", "intensity_field", "marker_shape", "toggle", "visible",
                 "aggregate", "tone", "split_fields", "split_domain"):
        assert name in layer_description, name


def test_release_1_10_opens_section_card_gates():
    """FEAT-1095: 1.10.0 opens the five section-card gates together; the committed artifact carries them."""
    from parrot.outputs.a2ui.catalog import export
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

    five = {ix.SECTION_CARDS, ix.HEAD_ICON, ix.HEAD_META, ix.LEDGER_SHARE_TOTAL, ix.SPLIT_CLICK}
    assert five <= ix.ENABLED_FEATURES
    assert PARROT_CATALOG_VERSION == "1.10.0"
    artifact, lock = export.render_artifact()
    assert artifact == ARTIFACT.read_text(encoding="utf-8")
    assert lock == LOCK.read_text(encoding="utf-8")
    components = json.loads(artifact)["components"]
    assert {"title", "icon", "meta", "children"} <= set(components["Section"]["properties"])
    for name in ("Chart", "DataTable", "InfoCard"):
        assert {"icon", "meta"} <= set(components[name]["properties"]), name
    table = json.dumps(components["DataTable"])
    assert '"shareOf"' in table and '"totalLabel"' in table
    assert '"pointClick"' in json.dumps(components["Chart"])
