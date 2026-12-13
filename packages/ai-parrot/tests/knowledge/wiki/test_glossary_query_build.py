"""Tests for glossary integration in ``wikitoolkit query`` and ``build``."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from parrot.knowledge.wiki import cli as wiki_cli
from parrot.knowledge.wiki.cli import wiki
from parrot.knowledge.wiki.glossary.markdown import write_through
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.render import estimate_tokens
from parrot.knowledge.wiki.glossary.service import GlossaryService


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, with_term: bool = True) -> Path:
    """Create and enter a minimal repository suitable for wiki builds."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.py").write_text("def fast_lane():\n    '''Fast lane helper.'''\n", encoding="utf-8")
    if with_term:
        write_through(
            GlossaryTerm(name="Fast Lane", definition="The quick SDD path."),
            tmp_path / "wiki" / "glossary",
        )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _build(*extra_args: str) -> Result:
    """Build the current repository without optional exports."""
    return CliRunner().invoke(wiki, ["build", "--no-export", "--no-graph", *extra_args])


def test_build_syncs_term_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Build mirrors tracked term files and removes terms for deleted files."""
    repo = _repo(tmp_path, monkeypatch)
    result = _build()
    assert result.exit_code == 0, result.output
    assert "Glossary: 1 term(s) updated, 0 removed" in result.output
    assert (repo / ".parrot" / "glossary" / "bank.json").exists()

    (repo / "wiki" / "glossary" / "fast-lane.md").unlink()
    result = _build()
    assert result.exit_code == 0, result.output
    assert "Glossary: 0 term(s) updated, 1 removed" in result.output
    assert asyncio.run(GlossaryService.from_root(repo).list_terms()) == []


def test_query_preamble_and_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Plain query output prepends definitions and reserves their token budget."""
    repo = _repo(tmp_path, monkeypatch)
    build_result = _build("--quiet")
    assert build_result.exit_code == 0, build_result.output
    assert "Glossary:" not in build_result.output

    budgets: list[int] = []
    pack_results = wiki_cli.pack_results

    def _recording_pack_results(rows: list[dict[str, object]], *, budget_tokens: int) -> object:
        budgets.append(budget_tokens)
        return pack_results(rows, budget_tokens=budget_tokens)

    monkeypatch.setattr(wiki_cli, "pack_results", _recording_pack_results)
    result = CliRunner().invoke(wiki, ["query", "fast lane", "--budget", "200"])
    assert result.exit_code == 0, result.output
    assert result.output.index("<glossary>") < result.output.index("# Wiki results for:")
    preamble = result.output.split("\n\n# Wiki results", maxsplit=1)[0]
    assert budgets == [max(200 - estimate_tokens(preamble), 1)]

    json_result = CliRunner().invoke(wiki, ["query", "fast lane", "--json"])
    assert json_result.exit_code == 0, json_result.output
    assert "<glossary>" not in json_result.output

    table_result = CliRunner().invoke(wiki, ["query", "fast lane", "--table"])
    assert table_result.exit_code == 0, table_result.output
    assert "<glossary>" not in table_result.output

    store_result = CliRunner().invoke(
        wiki,
        ["query", "fast lane", "--store", str(repo / ".parrot" / "wiki")],
    )
    assert store_result.exit_code == 0, store_result.output
    assert "<glossary>" not in store_result.output

    asyncio.run(
        GlossaryService.from_root(repo).add_term(
            GlossaryTerm(name="Phantom Term", definition="A term absent from the retrieval wiki."),
        )
    )
    no_results = CliRunner().invoke(wiki, ["query", "phantom term"])
    assert no_results.exit_code == 0, no_results.output
    assert no_results.output.index("<glossary>") < no_results.output.index("No wiki results for")


def test_query_without_glossary_is_unchanged_and_side_effect_free(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A repository without tracked terms neither emits nor creates a glossary."""
    repo = _repo(tmp_path, monkeypatch, with_term=False)
    assert _build("--quiet").exit_code == 0

    result = CliRunner().invoke(wiki, ["query", "fast lane"])
    assert result.exit_code == 0, result.output
    assert "<glossary>" not in result.output
    assert not (repo / ".parrot" / "glossary").exists()


def test_build_reports_glossary_sync_failure_without_failing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A glossary sync exception is a stderr warning, not a build failure."""
    _repo(tmp_path, monkeypatch)

    async def _fail_sync(*args: object, **kwargs: object) -> tuple[int, int, list[str]]:
        raise RuntimeError("broken glossary source")

    monkeypatch.setattr("parrot.knowledge.wiki.glossary.markdown.sync_from_source", _fail_sync)
    result = _build("--quiet")
    assert result.exit_code == 0, result.output
    assert "Glossary sync skipped: broken glossary source" in result.stderr


def test_build_removes_the_last_term_once_git_dropped_its_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deleting the last term file removes the directory too; the build still removes its term."""
    repo = _repo(tmp_path, monkeypatch)
    assert _build().exit_code == 0

    (repo / "wiki" / "glossary" / "fast-lane.md").unlink()
    (repo / "wiki" / "glossary").rmdir()
    result = _build()

    assert result.exit_code == 0, result.output
    assert "Glossary: 0 term(s) updated, 1 removed" in result.output
    assert asyncio.run(GlossaryService.from_root(repo).list_terms()) == []


def test_build_in_a_linked_worktree_leaves_the_glossary_plane_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """issue:828ab6a0be83 — only a main-checkout build syncs term files into the shared plane."""
    main = _repo(tmp_path / "main", monkeypatch)
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    subprocess.run(["git", "-C", str(main), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(main), *identity, "commit", "-q", "-m", "init"], check=True)
    worktree = tmp_path / "linked"
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", "-b", "linked", str(worktree)], check=True)

    monkeypatch.chdir(worktree)
    result = _build()
    assert result.exit_code == 0, result.output
    assert "Glossary sync skipped: wiki/glossary syncs from the main checkout only." in result.output
    assert not (main / ".parrot" / "glossary" / "bank.json").exists()

    monkeypatch.chdir(main)
    result = _build()
    assert result.exit_code == 0, result.output
    assert "Glossary: 1 term(s) updated, 0 removed" in result.output
