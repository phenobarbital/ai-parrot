"""Tests for the ``wikitoolkit glossary`` term-curation commands."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from parrot.knowledge.wiki.cli import wiki
from parrot.knowledge.wiki.glossary.markdown import sync_from_source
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


def test_cli_import_export(tmp_path: Path) -> None:
    """Terms exported from one plane import unchanged into another."""
    a, b, files = str(tmp_path / "a"), str(tmp_path / "b"), str(tmp_path / "files")
    _cli("add", "Fast Lane", "--definition", "Quick path.", "--dir", a)
    assert "exported 1" in _cli("export", files, "--dir", a).output
    assert "imported 1" in _cli("import", files, "--dir", b).output
    assert "term:fast-lane" in _cli("list", "--dir", b).output


def test_cli_import_reports_bad_files_and_exits_one(tmp_path: Path) -> None:
    """A broken term file is reported by name and makes the import exit 1."""
    source = tmp_path / "files"
    source.mkdir()
    (source / "broken.md").write_text("no frontmatter here\n", encoding="utf-8")
    result = _cli("import", str(source), "--dir", str(tmp_path / "plane"))
    assert result.exit_code == 1
    assert "imported 0 term(s)" in result.output
    assert "broken.md" in result.output


def test_cli_gaps(tmp_path: Path) -> None:
    """Gap candidates list by frequency, promote to a term, dismiss and vanish from the list."""
    plane = tmp_path / "plane"
    svc = GlossaryService.from_dir(plane, read_only=False)
    asyncio.run(svc.record_gaps(["TROC", "TROC", "KPI2"]))
    assert _cli("gaps", "list", "--dir", str(plane)).output.splitlines()[0].startswith("TROC")
    assert (
        _cli(
            "gaps", "promote", "TROC", "--name", "T-ROC", "--definition", "The company.", "--dir", str(plane)
        ).exit_code
        == 0
    )
    assert _cli("gaps", "dismiss", "KPI2", "--dir", str(plane)).exit_code == 0
    assert _cli("gaps", "list", "--dir", str(plane)).output.strip() == ""


def test_cli_gaps_promote_keeps_token_as_alias(tmp_path: Path) -> None:
    """The promoted term resolves through the original gap token."""
    plane = str(tmp_path / "plane")
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    asyncio.run(svc.record_gaps(["TROC"]))
    assert (
        _cli("gaps", "promote", "TROC", "--name", "T-ROC", "--definition", "The company.", "--dir", plane).exit_code
        == 0
    )
    assert "Name: T-ROC" in _cli("show", "TROC", "--dir", plane).output


def test_cli_gaps_purge_reports_count(tmp_path: Path) -> None:
    """A fresh gap is kept and purge reports zero removed rows."""
    plane = tmp_path / "plane"
    svc = GlossaryService.from_dir(plane, read_only=False)
    asyncio.run(svc.record_gaps(["FRESH"]))
    result = _cli("gaps", "purge", "--dir", str(plane))
    assert result.exit_code == 0
    assert "purged 0 gap candidate(s)" in result.output


def test_add_on_existing_term_keeps_unsupplied_fields(tmp_path: Path) -> None:
    plane = str(tmp_path / "plane")
    assert _cli("add", "Lane", "--definition", "old", "--alias", "track", "--dir", plane).exit_code == 0
    assert _cli("add", "Lane", "--definition", "new", "--dir", plane).exit_code == 0
    output = _cli("show", "lane", "--dir", plane).output
    assert "Definition: new" in output
    assert "Aliases: track" in output


def test_repo_plane_refuses_a_different_name_with_the_same_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded source file equals the new one on a collision; that is not a rename."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    assert _cli("add", "C++", "--definition", "A compiled language.", "--alias", "cpp").exit_code == 0

    result = _cli("add", "C#", "--definition", "A managed language.")

    assert result.exit_code != 0
    assert "name: C++" in (tmp_path / "wiki" / "glossary" / "c.md").read_text(encoding="utf-8")


_TRACKED_KPI = """---
name: KPI
aliases: [kpis]
related: [term:okr]
---
Old definition.

Long explanation.
"""


def _repo_with_term_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str) -> Path:
    """A fresh clone: a tracked term file and no built plane."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "wiki" / "glossary" / "kpi.md"
    source.parent.mkdir(parents=True)
    source.write_text(content, encoding="utf-8")
    return source


def test_add_on_a_fresh_clone_keeps_the_tracked_file_content(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _repo_with_term_file(tmp_path, monkeypatch, _TRACKED_KPI)

    assert _cli("add", "KPI", "--definition", "New definition.").exit_code == 0

    text = source.read_text(encoding="utf-8")
    for kept in ("New definition.", "kpis", "term:okr", "Long explanation."):
        assert kept in text


def test_edit_reads_a_file_changed_since_the_last_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _repo_with_term_file(tmp_path, monkeypatch, _TRACKED_KPI)
    assert _cli("add", "KPI", "--definition", "First.").exit_code == 0
    source.write_text(source.read_text(encoding="utf-8").replace("Long explanation.", "Pulled change."), "utf-8")

    assert _cli("edit", "KPI", "--add-alias", "indicator").exit_code == 0

    text = source.read_text(encoding="utf-8")
    assert "Pulled change." in text and "indicator" in text


def test_add_refuses_to_replace_an_unreadable_term_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _repo_with_term_file(tmp_path, monkeypatch, "no frontmatter here\n")

    result = _cli("add", "KPI", "--definition", "New definition.")

    assert result.exit_code != 0
    assert "kpi.md" in result.output
    assert source.read_text(encoding="utf-8") == "no frontmatter here\n"


_HAND_NAMED_KPI = """---
name: KPI
aliases: [kpis]
---
Old definition.
"""


def _repo_with_hand_named_kpi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository whose KPI term lives in ``key-metric.md``, not in ``kpi.md``."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "wiki" / "glossary" / "key-metric.md"
    source.parent.mkdir(parents=True)
    source.write_text(_HAND_NAMED_KPI, encoding="utf-8")
    return source


def test_term_verbs_write_through_to_a_hand_named_term_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """add, edit and deprecate rewrite the file that holds the term; no second ``<slug>.md`` appears."""
    source = _repo_with_hand_named_kpi(tmp_path, monkeypatch)

    assert _cli("add", "KPI", "--definition", "First.").exit_code == 0
    assert _cli("edit", "KPI", "--add-alias", "indicator").exit_code == 0
    assert _cli("deprecate", "KPI").exit_code == 0

    assert sorted(path.name for path in source.parent.iterdir()) == ["key-metric.md"]
    text = source.read_text(encoding="utf-8")
    for kept in ("First.", "kpis", "indicator", "status: deprecated"):
        assert kept in text
    service = GlossaryService.from_root(tmp_path)
    assert asyncio.run(service.list_term_sources()) == {"term:kpi": "key-metric.md"}


def test_remove_deletes_the_hand_named_file_and_spares_another_terms_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """remove deletes the file that defines the term, so a rebuild cannot bring the term back."""
    source = _repo_with_hand_named_kpi(tmp_path, monkeypatch)
    other = source.parent / "kpi.md"
    other.write_text("---\nname: Key Process Index\n---\nAnother term.\n", encoding="utf-8")
    assert _cli("add", "KPI", "--definition", "First.").exit_code == 0

    result = _cli("remove", "KPI")

    assert result.exit_code == 0
    assert "key-metric.md" in result.output
    assert not source.exists()
    assert other.exists()
    service = GlossaryService.from_root(tmp_path)
    asyncio.run(sync_from_source(service, source.parent))
    assert asyncio.run(service.list_term_sources()) == {"term:key-process-index": "kpi.md"}


def _main_and_worktree(tmp_path: Path) -> tuple[Path, Path]:
    """Create a repository with one commit and a linked worktree of it."""
    main = tmp_path / "main"
    worktree = tmp_path / "linked"
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    subprocess.run(["git", "-C", str(main), *identity, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", "-b", "linked", str(worktree)], check=True)
    return main, worktree


def test_repo_write_verbs_run_from_the_main_checkout_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:828ab6a0be83 — repository-plane write verbs are refused in a linked worktree; reads still work."""
    main, worktree = _main_and_worktree(tmp_path)
    monkeypatch.chdir(worktree)
    refused = _cli("add", "Fast Lane", "--definition", "Quick path.")
    assert refused.exit_code == 2
    assert "must run from the main checkout" in refused.output
    assert not (main / ".parrot" / "glossary").exists()
    assert not (main / "wiki").exists() and not (worktree / "wiki").exists()

    monkeypatch.chdir(main)
    assert _cli("add", "Fast Lane", "--definition", "Quick path.").exit_code == 0
    monkeypatch.chdir(worktree)
    assert "term:fast-lane" in _cli("list").output
    for args in (("edit", "fast lane", "--definition", "Other."), ("remove", "fast lane"), ("gaps", "purge")):
        assert _cli(*args).exit_code == 2, args
    assert (main / "wiki" / "glossary" / "fast-lane.md").exists()
    # An explicit --dir plane is not the repository plane: it stays writable from anywhere.
    assert _cli("add", "Other", "--definition", "Elsewhere.", "--dir", str(tmp_path / "plane")).exit_code == 0
