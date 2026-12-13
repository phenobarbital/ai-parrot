"""Tests for glossary layer locations and compiled alias-bank helpers."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from parrot.knowledge.wiki.glossary.bank import BANK_NAME, find_repo_plane_dir, load_bank, merge_banks, write_bank
from parrot.knowledge.wiki.glossary.locations import layer_dirs
from parrot.knowledge.wiki.project import WikiProjectConfig


def _entry(term_id: str, name: str, aliases: list[str], layer: str) -> dict[str, Any]:
    """Build a minimal compiled-bank entry for a test."""
    return {"term_id": term_id, "name": name, "definition": "d", "aliases": aliases, "layer": layer}


def test_layer_dirs_order(tmp_path: Path) -> None:
    """Deployment directories follow precedence and reject unsafe segments."""
    names = [layer for layer, _ in layer_dirs(tmp_path, "bot1", "acme")]
    assert names == ["agent_tenant", "agent", "shared_tenant", "shared"]
    assert [layer for layer, _ in layer_dirs(tmp_path, "bot1", None)] == ["agent", "shared"]
    assert layer_dirs(tmp_path, "HR Bot", None)[0][1].name == "glossary"
    with pytest.raises(ValueError):
        layer_dirs(tmp_path, "../x", None)
    with pytest.raises(ValueError):
        layer_dirs(tmp_path, "bot1", "../acme")


def test_merge_banks_shadowing() -> None:
    """Higher layers shadow normalized names and aliases but preserve senses."""
    high = {
        "schema_version": 1,
        "version": "a",
        "entries": [
            _entry("term:lane.a", "Lane", ["lane"], "agent"),
            _entry("term:lane.b", "Lane", ["lane"], "agent"),
        ],
    }
    low = {
        "schema_version": 1,
        "version": "b",
        "entries": [
            _entry("term:lane", "Lane", ["lane"], "shared"),
            _entry("term:road", "Road", ["road", "lane"], "shared"),
        ],
    }

    merged = merge_banks([high, low])

    assert merged["version"] == "a+b"
    assert [entry["term_id"] for entry in merged["entries"]] == [
        "term:lane.a",
        "term:lane.b",
        "term:road",
    ]
    assert merged["entries"][2]["aliases"] == ["road"]
    assert high["entries"][0]["aliases"] == ["lane"]
    assert low["entries"][1]["aliases"] == ["road", "lane"]


def test_bank_roundtrip_and_rejects(tmp_path: Path) -> None:
    """Banks round-trip while invalid JSON and schema versions fail closed."""
    bank = {"schema_version": 1, "version": "1", "entries": []}
    assert write_bank(tmp_path, bank) == tmp_path / BANK_NAME
    loaded = load_bank(tmp_path)
    assert loaded is not None
    assert loaded["version"] == "1"

    (tmp_path / BANK_NAME).write_text('{"schema_version": 2, "entries": []}', encoding="utf-8")
    assert load_bank(tmp_path) is None
    (tmp_path / BANK_NAME).write_text("garbage", encoding="utf-8")
    assert load_bank(tmp_path) is None


def test_find_repo_plane_dir_from_worktree(tmp_path: Path) -> None:
    """Repository discovery resolves both a checkout and its linked worktree."""
    main = tmp_path / "main"
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(main),
            "-c",
            "user.email=t@t",
            "-c",
            "user.name=t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        check=True,
    )
    plane = main / ".parrot" / "glossary"
    plane.mkdir(parents=True)
    write_bank(plane, {"schema_version": 1, "version": "1", "entries": []})
    (main / "sub").mkdir()
    assert find_repo_plane_dir(main / "sub") == plane.resolve()

    worktree = tmp_path / "wt"
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", str(worktree)], check=True)
    assert find_repo_plane_dir(worktree) == plane.resolve()

    (plane / BANK_NAME).unlink()
    assert find_repo_plane_dir(main) is None


def test_wiki_project_config_glossary_paths(tmp_path: Path) -> None:
    """Project configuration exposes the tracked source and shared plane paths."""
    config = WikiProjectConfig()
    assert config.glossary_source == "wiki/glossary"
    assert config.glossary_path(tmp_path) == tmp_path / ".parrot" / "glossary"


def test_bank_module_is_light() -> None:
    """Importing the hook-path bank module does not pull in project config."""
    code = (
        "import sys; import parrot.knowledge.wiki.glossary.bank; "
        "sys.stdout.write(str('parrot.knowledge.wiki.project' in sys.modules))"
    )
    source_root = Path(__file__).parents[3] / "src"
    environment = {**os.environ, "PYTHONPATH": str(source_root)}
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env=environment,
    )
    assert result.stdout == "False"
