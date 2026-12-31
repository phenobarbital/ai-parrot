"""Contract tests for packaged and user convention packs."""

from pathlib import Path
import tomllib

import pytest
import yaml
from pydantic import ValidationError

from parrot.sdd.conventions.packs import RulePack, load_packs, select_packs
from parrot.sdd.conventions.detect import StackProfile


@pytest.fixture
def user_packs(tmp_path: Path) -> Path:
    """Provide an isolated user pack directory."""
    directory = tmp_path / "packs"
    directory.mkdir()
    return directory


def pack_data(name: str = "custom") -> dict:
    """Return a minimal valid pack."""
    return {
        "name": name,
        "version": 2,
        "title": "Custom",
        "detect": {"signals": ["python", "uv"], "any_files": ["packages/**/*.py"]},
        "applies_to": ["**/*.py"],
        "params": {"x": "value"},
        "notes": [{"id": "example", "rule": "$x and ${x} and $$state", "body": "${x} $$lib"}],
    }


def test_load_packs_ships_four_valid_packs(tmp_path: Path) -> None:
    """The four resources load and are included in package data, not the asset manifest."""
    packs, warnings = load_packs(user_dir=None)
    assert not warnings
    assert [pack.name for pack in packs] == ["cython", "python", "rust-pyo3", "svelte5-typescript"]
    for pack in packs:
        assert pack.origin == "package"
        assert all(note.source == f"pack:{pack.name}@{pack.version}" for note in pack.notes)
        assert all(note.applies_to == pack.applies_to for note in pack.notes)
    root = Path(__file__).resolve().parents[2]
    with (root / "pyproject.toml").open("rb") as handle:
        project = tomllib.load(handle)
    assert "conventions/packs/*.yaml" in project["tool"]["setuptools"]["package-data"]["parrot.sdd"]
    manifest = (root / "src/parrot/sdd/_assets/manifest.json").read_text(encoding="utf-8")
    assert "conventions/packs/" not in manifest


def test_load_packs_user_pack_added_and_same_name_replaces(user_packs: Path) -> None:
    """A valid override replaces the package pack and reports its name."""
    for name in ("custom", "python"):
        (user_packs / f"{name}.yaml").write_text(yaml.safe_dump(pack_data(name)), encoding="utf-8")
    packs, warnings = load_packs(user_dir=user_packs)
    by_name = {pack.name: pack for pack in packs}
    assert len(packs) == 5
    assert by_name["custom"].origin == by_name["python"].origin == "user"
    assert by_name["python"].version == 2
    assert any("python" in warning for warning in warnings)
    assert by_name["custom"].notes[0].source == "pack:custom@2"


def test_load_packs_invalid_user_pack_skipped(user_packs: Path) -> None:
    """Unsafe YAML, invalid schema and invalid templates cannot replace a pack."""
    (user_packs / "bad.yaml").write_text("!!python/object:builtins.object {}", encoding="utf-8")
    invalid = pack_data("python")
    invalid["unknown"] = True
    (user_packs / "schema.yaml").write_text(yaml.safe_dump(invalid), encoding="utf-8")
    invalid = pack_data("python")
    invalid["notes"][0]["body"] = "$missing"
    (user_packs / "template.yaml").write_text(yaml.safe_dump(invalid), encoding="utf-8")
    packs, warnings = load_packs(user_dir=user_packs)
    assert len(warnings) == 3
    assert next(pack for pack in packs if pack.name == "python").origin == "package"


@pytest.mark.parametrize("field", ["rule", "body"])
@pytest.mark.parametrize("value", ["$missing", "${missing}", "$", "${broken"])
def test_pack_placeholder_without_default_fails(field: str, value: str) -> None:
    """Missing defaults and malformed placeholders fail in either field."""
    data = pack_data()
    data["notes"][0][field] = value
    with pytest.raises(ValidationError):
        RulePack.model_validate(data)


def test_pack_literal_dollars_and_explicit_scope() -> None:
    """Escaped dollars require no defaults, and explicit note scope is retained."""
    data = pack_data()
    data["notes"][0]["applies_to"] = ["src/*.py"]
    pack = RulePack.model_validate(data)
    assert pack.notes[0].rule == "$x and ${x} and $$state"
    assert pack.notes[0].body == "${x} $$lib"
    assert pack.notes[0].applies_to == ["src/*.py"]


def test_select_packs_by_signals_and_files() -> None:
    """All signals and one tracked file must match, including deep recursive globs."""
    pack = RulePack.model_validate(pack_data())
    assert select_packs([pack], StackProfile(signals=["python"], params={}), ["packages/a/src/x/y.py"]) == []
    profile = StackProfile(signals=["python", "uv"], params={})
    assert select_packs([pack], profile, ["packages/a/src/x/y.py"]) == [pack]
    assert select_packs([pack], profile, ["other/a.py"]) == []
    pack.detect.any_files = []
    assert select_packs([pack], profile, []) == [pack]
