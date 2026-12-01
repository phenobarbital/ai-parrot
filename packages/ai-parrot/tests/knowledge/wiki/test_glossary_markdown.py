"""Tests for glossary Markdown import, export, and source synchronization."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.knowledge.wiki.glossary.markdown import (
    export_terms,
    import_terms,
    parse_term_file,
    remove_source_file,
    render_term_file,
    sync_from_source,
    term_file_name,
    write_through,
)
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService


def _svc(path: Path) -> GlossaryService:
    """Return a writable glossary service rooted at ``path``."""
    return GlossaryService.from_dir(path, read_only=False)


async def test_markdown_roundtrip(tmp_path: Path) -> None:
    """Exporting and importing preserves every GlossaryTerm field."""
    term = GlossaryTerm(
        name="Sábana",
        sense="sales",
        definition="Weekly consolidated sales report by store.",
        body="Optional **long** explanation.\n\nWith another paragraph.",
        aliases=["weekly sheet"],
        language="es",
        status="deprecated",
        case_sensitive=True,
        replaced_by="term:sabana.monthly",
        related=["term:report"],
        defines=["file:wiki/sales.md"],
    )
    source = _svc(tmp_path / "a")
    await source.add_term(term)

    target_dir = tmp_path / "files"
    assert await export_terms(source, target_dir) == 1
    assert parse_term_file(target_dir / "sabana.sales.md") == term

    destination = _svc(tmp_path / "b")
    imported, errors = await import_terms(destination, target_dir)
    assert (imported, errors) == (1, [])
    assert await destination.list_terms() == await source.list_terms()


@pytest.mark.parametrize(
    ("frontmatter", "message"),
    [
        ("nome: x", "nome"),
        ("aliases: [x]", "name"),
    ],
)
async def test_import_bad_file_skipped(tmp_path: Path, frontmatter: str, message: str) -> None:
    """An invalid file is reported while valid siblings are still imported."""
    (tmp_path / "bad.md").write_text(f"---\n{frontmatter}\n---\nDef.\n", encoding="utf-8")
    (tmp_path / "ok.md").write_text("---\nname: Ok\n---\nFine.\n", encoding="utf-8")

    imported, errors = await import_terms(_svc(tmp_path / "plane"), tmp_path)

    assert imported == 1
    assert len(errors) == 1
    assert "bad.md" in errors[0]
    assert message in errors[0]


def test_render_omits_defaults_and_preserves_paragraphs(tmp_path: Path) -> None:
    """Minimal frontmatter omits model defaults and body Markdown round-trips."""
    term = GlossaryTerm(name="Lane", definition="A delivery path.", body="First body paragraph.\n\nSecond one.")

    rendered = render_term_file(term)

    assert rendered.startswith("---\nname: Lane\n---\n")
    default_keys = ("sense", "aliases", "language", "status", "case_sensitive", "replaced_by", "related", "defines")
    for default_key in default_keys:
        assert f"{default_key}:" not in rendered
    path = tmp_path / "lane.md"
    path.write_text(rendered, encoding="utf-8")
    assert parse_term_file(path) == term


def test_write_through_and_remove_source_file(tmp_path: Path) -> None:
    """Write-through and deletion use the stable sensed term filename."""
    source_dir = tmp_path / "nested" / "glossary"
    term = GlossaryTerm(name="Lane", sense="sdd", definition="Path.")

    path = write_through(term, source_dir)

    assert path == source_dir / "lane.sdd.md"
    assert term_file_name(term) == "lane.sdd.md"
    assert path.is_file()
    assert remove_source_file("term:lane.sdd", source_dir)
    assert not path.exists()
    assert not remove_source_file("term:lane.sdd", source_dir)


def test_write_through_reuses_a_named_file_and_remove_matches_by_term(tmp_path: Path) -> None:
    """A hand-named file is rewritten in place and removed by the term it defines, not by its name."""
    source_dir = tmp_path / "glossary"
    term = GlossaryTerm(name="Lane", definition="Path.")

    path = write_through(term, source_dir, "my-lane.md")

    assert path == source_dir / "my-lane.md"
    assert not (source_dir / "lane.md").exists()
    with pytest.raises(ValueError, match="invalid glossary term file name"):
        write_through(term, source_dir, "../escape.md")
    other = write_through(GlossaryTerm(name="Other", definition="x"), source_dir, "lane.md")
    broken = source_dir / "gone.md"
    broken.write_text("no frontmatter\n", encoding="utf-8")

    assert remove_source_file("term:lane", source_dir) == [path]
    assert other.exists()
    assert remove_source_file("term:gone", source_dir) == [broken]
    assert remove_source_file("term:lane", tmp_path / "missing") == []


async def test_sync_from_source(tmp_path: Path) -> None:
    """Sync adds, updates, removes, preserves local terms, and is a no-op when unchanged."""
    service = _svc(tmp_path / "plane")
    source_dir = tmp_path / "glossary"
    path_a = write_through(GlossaryTerm(name="A", definition="a"), source_dir)
    write_through(GlossaryTerm(name="B", definition="b"), source_dir)
    await service.add_term(GlossaryTerm(name="Local", definition="kept"))

    assert await sync_from_source(service, source_dir) == (2, 0, [])
    assert await service.list_term_sources() == {"term:a": "a.md", "term:b": "b.md"}

    version = await service.version()
    assert await sync_from_source(service, source_dir) == (0, 0, [])
    assert await service.version() == version

    write_through(GlossaryTerm(name="A", definition="changed"), source_dir)
    path_a.with_name("b.md").unlink()
    assert await sync_from_source(service, source_dir) == (1, 1, [])
    assert (await service.get_term("term:a")).definition == "changed"
    assert {term.name for term in await service.list_terms()} == {"A", "Local"}


async def test_sync_bad_file_is_reported_without_removing_other_sources(tmp_path: Path) -> None:
    """A present invalid source is skipped and does not interfere with valid source tracking."""
    service = _svc(tmp_path / "plane")
    source_dir = tmp_path / "glossary"
    write_through(GlossaryTerm(name="A", definition="a"), source_dir)
    assert await sync_from_source(service, source_dir) == (1, 0, [])
    (source_dir / "bad.md").write_text("---\nunknown: true\n---\nBad.\n", encoding="utf-8")

    upserted, removed, errors = await sync_from_source(service, source_dir)

    assert (upserted, removed) == (0, 0)
    assert len(errors) == 1 and "bad.md" in errors[0]
    assert await service.get_term("term:a") is not None


async def test_sync_missing_directory_is_a_no_op(tmp_path: Path) -> None:
    """A missing tracked source directory does not change the plane."""
    service = _svc(tmp_path / "plane")
    await service.add_term(GlossaryTerm(name="Local", definition="kept"))
    version = await service.version()

    assert await sync_from_source(service, tmp_path / "missing") == (0, 0, [])
    assert await service.version() == version


async def test_sync_replaces_term_whose_file_gained_a_sense(tmp_path: Path) -> None:
    service = _svc(tmp_path / "plane")
    source = tmp_path / "terms"
    source.mkdir()
    (source / "lane.md").write_text("---\nname: Lane\n---\nA path.\n", encoding="utf-8")
    assert await sync_from_source(service, source) == (1, 0, [])

    (source / "lane.md").write_text("---\nname: Lane\nsense: sdd\n---\nA path.\n", encoding="utf-8")

    assert await sync_from_source(service, source) == (1, 1, [])
    assert list(await service.list_term_sources()) == ["term:lane.sdd"]


def test_definition_with_a_blank_line_is_refused() -> None:
    """A term file keeps only the first paragraph as definition, so more would be lost on export."""
    with pytest.raises(ValueError, match="paragraph"):
        GlossaryTerm(name="Lane", definition="para one\n\npara two")


def test_roundtrip_keeps_body_indentation(tmp_path: Path) -> None:
    term = GlossaryTerm(name="Lane", definition="A path.", body="    indented code\nmore")
    path = tmp_path / "lane.md"
    path.write_text(render_term_file(term), encoding="utf-8")
    assert parse_term_file(path) == term
