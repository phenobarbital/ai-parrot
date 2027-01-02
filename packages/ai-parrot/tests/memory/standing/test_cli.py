"""Contract tests for standing index writes and checks."""

import json
from pathlib import Path
import subprocess

import pytest
from click.testing import CliRunner

from parrot.memory.standing.cli import adr_status_resolver, standing
from parrot.knowledge.wiki.repo_scan import is_wiki_relevant, discover_repo_files


@pytest.fixture(autouse=True)
def isolated_packs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent user pack configuration from affecting command tests."""
    import parrot.sdd.conventions.packs as packs

    monkeypatch.setattr(packs, "load_packs", lambda: ([], []))


def _note(root: Path, extra: str = "") -> Path:
    """Write one valid standing note."""
    path = root / "sdd/standing/notes/example.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nid: example\nrule: Follow this rule.\n{extra}---\n", encoding="utf-8")
    return path


def test_standing_index_writes_and_checks(tmp_path: Path) -> None:
    """Check empty stores, drift, repair, and removal of the final note."""
    runner = CliRunner()
    args = ["index", "--path", str(tmp_path)]
    index = tmp_path / "sdd/standing/INDEX.md"
    assert runner.invoke(standing, args + ["--check"]).exit_code == 0
    assert not index.exists()
    note = _note(tmp_path)
    assert runner.invoke(standing, args + ["--check"]).exit_code == 1
    assert not index.exists()
    assert runner.invoke(standing, args).exit_code == 0
    assert "[example]" in index.read_text(encoding="utf-8")
    assert runner.invoke(standing, args + ["--check"]).exit_code == 0
    note.unlink()
    assert runner.invoke(standing, args + ["--check"]).exit_code == 1
    assert runner.invoke(standing, args).exit_code == 0
    assert "[example]" not in index.read_text(encoding="utf-8")


def test_index_rejects_invalid_and_unsafe_paths(tmp_path: Path) -> None:
    """Invalid notes and symlinked destinations cannot overwrite an index."""
    runner = CliRunner()
    args = ["index", "--path", str(tmp_path)]
    note = _note(tmp_path)
    assert runner.invoke(standing, args).exit_code == 0
    index = tmp_path / "sdd/standing/INDEX.md"
    before = index.read_bytes()
    note.write_text("invalid", encoding="utf-8")
    assert runner.invoke(standing, args).exit_code == 1
    assert index.read_bytes() == before
    index.unlink()
    target = tmp_path / "target"
    target.write_text("untouched", encoding="utf-8")
    index.symlink_to(target)
    assert runner.invoke(standing, args).exit_code == 1
    assert target.read_text(encoding="utf-8") == "untouched"


def test_index_rejects_symlinked_parent(tmp_path: Path) -> None:
    """A symlinked standing directory cannot redirect reads or writes."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "sdd").mkdir()
    (tmp_path / "sdd/standing").symlink_to(outside, target_is_directory=True)
    result = CliRunner().invoke(standing, ["index", "--path", str(tmp_path), "--check"])
    assert result.exit_code == 1
    assert not (outside / "INDEX.md").exists()


def test_standing_lint_exit_codes_and_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """JSON stays parseable while warnings and errors use their expected exits."""
    import parrot.sdd.conventions.packs as packs

    monkeypatch.setattr(packs, "load_packs", lambda: ([], ["pack warning"]))
    runner = CliRunner()
    args = ["lint", "--path", str(tmp_path), "--json"]
    result = runner.invoke(standing, args)
    assert result.exit_code == 0
    assert json.loads(result.stdout)["findings"] == []
    assert "pack warning" in result.stderr
    _note(tmp_path)
    result = runner.invoke(standing, args)
    assert result.exit_code == 1
    assert "index-drift" in {item["code"] for item in json.loads(result.stdout)["findings"]}


def test_index_refuses_unaccepted_adr(tmp_path: Path) -> None:
    """Index repair validates ADR status before writing."""
    _note(tmp_path, "source: adr:ADR-2\n")
    adr = tmp_path / "docs/adr/0002-example.md"
    adr.parent.mkdir(parents=True)
    adr.write_text("---\nid: ADR-2\nstatus: Proposed\n---\n\n## Decision\nChoose this.\n", encoding="utf-8")
    result = CliRunner().invoke(standing, ["index", "--path", str(tmp_path)])
    assert result.exit_code == 1
    assert "adr-not-accepted" in result.output
    assert not (tmp_path / "sdd/standing/INDEX.md").exists()


def test_wiki_registers_standing_lazily() -> None:
    """The wiki command exposes the standing group through its lazy registration."""
    from parrot.knowledge.wiki.cli import wiki
    from parrot.knowledge.wiki.lazy_commands import LazyGroup

    assert isinstance(wiki.commands["standing"], LazyGroup)
    result = CliRunner().invoke(wiki, ["standing", "--help"])
    assert result.exit_code == 0
    assert "index" in result.output and "lint" in result.output


def test_adr_status_resolver_reads_decision_files(tmp_path: Path) -> None:
    """Read accepted and proposed decisions from nested configured paths."""
    path = tmp_path / "docs/adr/nested"
    path.mkdir(parents=True)
    for number, status in ((1, "Accepted"), (2, "Proposed")):
        (path / f"{number:04d}-example.md").write_text(
            f"---\nid: ADR-{number}\nstatus: {status}\n---\n\n## Decision\nChoose this.\n", encoding="utf-8"
        )
    resolve = adr_status_resolver(tmp_path)
    assert resolve("ADR-1") == "accepted"
    assert resolve("ADR-2") == "proposed"
    assert resolve("ADR-3") is None


def test_standing_note_is_wiki_relevant(tmp_path: Path) -> None:
    """A tracked note is discovered as a wiki-relevant Markdown document."""
    note = _note(tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", str(note)], check=True)
    relative = "sdd/standing/notes/example.md"
    assert is_wiki_relevant(relative)
    assert relative in discover_repo_files(tmp_path)


def test_adr_status_resolver_finds_declared_frontmatter_id(tmp_path: Path) -> None:
    """An id that is not a parser alias still resolves by its frontmatter value."""
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "http-stack.md").write_text(
        "---\nid: ADR-SEED-0004\nstatus: accepted\n---\n\n## Decision\n\nUse aiohttp.\n", encoding="utf-8"
    )

    assert adr_status_resolver(tmp_path)("ADR-SEED-0004") == "accepted"
