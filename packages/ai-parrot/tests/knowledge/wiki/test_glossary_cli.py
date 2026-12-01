"""Tests for the ``wikitoolkit glossary`` term-curation commands."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from parrot.knowledge.wiki.cli import wiki
from parrot.knowledge.wiki.glossary.service import GlossaryService


def _cli(*args: str) -> Result:
    """Invoke the glossary command without hiding unexpected exceptions."""
    return CliRunner().invoke(wiki, ["glossary", *args], catch_exceptions=False)


def test_host_cli_import_keeps_glossary_cli_lazy() -> None:
    """Importing the host CLI does not import the glossary implementation."""
    code = (
        "import sys; "
        "import parrot.knowledge.wiki.cli; "
        "assert 'parrot.knowledge.wiki.glossary.cli' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_cli_glossary_verbs(tmp_path: Path) -> None:
    """All term verbs operate against an explicit deployment plane."""
    plane = str(tmp_path / "plane")
    result = _cli("add", "Sábana", "--definition", "Weekly report.", "--alias", "weekly sheet", "--dir", plane)
    assert result.exit_code == 0
    assert "Weekly report." in _cli("show", "weekly sheet", "--dir", plane).output
    assert "term:sabana" in _cli("list", "--dir", plane).output
    assert _cli("edit", "sabana", "--add-alias", "la sabana", "--dir", plane).exit_code == 0
    assert "<glossary>" in _cli("resolve", "send la sabana", "--dir", plane).output
    assert _cli("rebuild-bank", "--dir", plane).exit_code == 0
    assert _cli("deprecate", "sabana", "--dir", plane).exit_code == 0
    assert "deprecated" in _cli("list", "--status", "deprecated", "--json", "--dir", plane).output
    assert _cli("remove", "term:sabana", "--dir", plane).exit_code == 0


def test_repo_plane_write_through(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Repository writes mirror tracked files while an initial read stays side-effect free."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(wiki, ["glossary", "list"])
    assert result.exit_code != 0
    assert "no glossary yet" in result.output
    assert not (tmp_path / ".parrot" / "glossary").exists()

    assert _cli("add", "Fast Lane", "--definition", "Quick path.").exit_code == 0
    source_path = tmp_path / "wiki" / "glossary" / "fast-lane.md"
    assert source_path.exists()

    service = GlossaryService.from_root(tmp_path)
    assert asyncio.run(service.list_term_sources()) == {"term:fast-lane": "fast-lane.md"}

    assert _cli("edit", "fast lane", "--definition", "Faster path.").exit_code == 0
    assert "Faster path." in source_path.read_text(encoding="utf-8")
    assert _cli("deprecate", "fast lane").exit_code == 0
    assert "status: deprecated" in source_path.read_text(encoding="utf-8")
    assert _cli("remove", "fast lane").exit_code == 0
    assert not source_path.exists()


def test_unknown_term_and_empty_resolution_are_click_errors_or_messages(tmp_path: Path) -> None:
    """Unknown references fail clearly and empty resolution is explicit."""
    plane = str(tmp_path / "plane")
    assert _cli("add", "Known", "--definition", "Known definition.", "--dir", plane).exit_code == 0
    unknown = _cli("show", "missing", "--dir", plane)
    assert unknown.exit_code != 0
    assert "unknown glossary term" in unknown.output
    assert _cli("resolve", "nothing relevant", "--dir", plane).output.strip() == "no glossary terms found"


def test_edit_rejects_over_long_definition(tmp_path: Path) -> None:
    """An invalid edit is refused and the plane stays readable."""
    plane = str(tmp_path / "plane")
    assert _cli("add", "Lane", "--definition", "A path.", "--dir", plane).exit_code == 0
    assert _cli("edit", "lane", "--definition", "x" * 401, "--dir", plane).exit_code != 0
    assert "A path." in _cli("show", "lane", "--dir", plane).output


@pytest.mark.parametrize(
    "args",
    [("show", "x"), ("list",), ("edit", "x"), ("deprecate", "x"), ("remove", "x"), ("rebuild-bank",)],
)
def test_non_creating_verbs_leave_a_missing_plane_alone(tmp_path: Path, args: tuple[str, ...]) -> None:
    """Only an explicit add creates a plane."""
    plane = tmp_path / "missing"
    result = _cli(*args, "--dir", str(plane))
    assert result.exit_code != 0
    assert "no glossary yet" in result.output
    assert not plane.exists()
