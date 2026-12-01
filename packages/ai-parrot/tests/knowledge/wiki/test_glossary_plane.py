"""Tests for the glossary SQLite plane and service."""

from __future__ import annotations

import pytest

from parrot.knowledge.wiki.glossary.bank import load_bank
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService


@pytest.fixture
def service(tmp_path):
    """Return a writable isolated glossary plane."""
    return GlossaryService.from_dir(tmp_path / "plane", layer="shared", read_only=False)


async def test_add_term_writes_bank(service):
    """Adding a term persists its page and compiled aliases."""
    term_id = await service.add_term(GlossaryTerm(name="Sábana", definition="Weekly report.", aliases=["weekly sheet"]))
    assert term_id == "term:sabana"
    bank = load_bank(service.plane_dir)
    assert bank is not None
    assert bank["entries"][0]["aliases"] == ["sabana", "weekly sheet"]
    assert bank["entries"][0]["layer"] == "shared"
    assert await service.version()


async def test_edges_replaced_not_dropped(service):
    """Updating a term replaces only its outgoing glossary edges."""
    await service.add_term(GlossaryTerm(name="A", definition="a", related=["term:b"]))
    await service.add_term(GlossaryTerm(name="B", definition="b", related=["term:a"]))
    await service.add_term(GlossaryTerm(name="A", definition="a", related=[]))

    edges = await service.store.dump_edges()
    assert {tuple(edge[key] for key in ("src", "dst", "rel")) for edge in edges} == {
        ("term:b", "term:a", "related_term")
    }


async def test_get_term_by_id_name_alias(service):
    """The service resolves ids, canonical names, and aliases."""
    await service.add_term(GlossaryTerm(name="Fast Lane", definition="x", aliases=["fl-path"]))
    for ref in ("term:fast-lane", "fast lane", "FL-PATH"):
        resolved = await service.get_term(ref)
        assert resolved is not None
        assert resolved.name == "Fast Lane"


async def test_name_collision(service):
    """Unsensed canonical-name collisions are rejected."""
    await service.add_term(GlossaryTerm(name="Lane", definition="x"))
    with pytest.raises(ValueError, match="term:lane"):
        await service.add_term(GlossaryTerm(name="Lane", sense="road", definition="y"))


async def test_sensed_name_collision_is_allowed(service):
    """Distinct sensed terms may share a normalized canonical name."""
    await service.add_term(GlossaryTerm(name="Lane", sense="road", definition="road"))
    await service.add_term(GlossaryTerm(name="Lane", sense="path", definition="path"))
    assert {term.sense for term in await service.list_terms()} == {"road", "path"}


async def test_deprecate_and_remove_rebuild_bank(service):
    """Deprecation remains visible in the bank and removal removes it."""
    term_id = await service.add_term(GlossaryTerm(name="Lane", definition="x"), source_file="terms.md")
    before = await service.version()
    assert await service.deprecate_term(term_id, replaced_by="term:road")
    assert await service.version() != before
    bank = load_bank(service.plane_dir)
    assert bank is not None
    assert bank["entries"][0]["status"] == "deprecated"
    assert await service.list_term_sources() == {term_id: "terms.md"}
    assert await service.remove_term(term_id)
    bank = load_bank(service.plane_dir)
    assert bank is not None and bank["entries"] == []


def test_read_only_from_dir_creates_nothing(tmp_path):
    """Opening a missing read-only plane never creates its directory."""
    GlossaryService.from_dir(tmp_path / "missing")
    assert not (tmp_path / "missing").exists()


async def test_get_term_prefers_name_over_alias(service):
    await service.add_term(GlossaryTerm(name="Alpha", definition="First.", aliases=["lane"]))
    await service.add_term(GlossaryTerm(name="Lane", definition="Second."))
    assert (await service.get_term("LANE")).name == "Lane"


async def test_deprecate_by_name_keeps_source_file(service):
    term_id = await service.add_term(GlossaryTerm(name="Fast Lane", definition="A path."), source_file="fast-lane.md")
    assert await service.deprecate_term("Fast Lane")
    assert await service.list_term_sources() == {term_id: "fast-lane.md"}


def test_read_only_from_dir_missing_plane_is_a_complete_store(tmp_path):
    missing = GlossaryService.from_dir(tmp_path / "missing")
    assert missing.store.read_only
    assert missing.store.db_path == tmp_path / "missing" / "glossary.db"
    assert not (tmp_path / "missing").exists()


async def test_distinct_names_with_one_slug_are_refused(service):
    """``C``, ``C++`` and ``C#`` share a slug; they must not overwrite each other."""
    await service.add_term(GlossaryTerm(name="C", definition="The language."))
    with pytest.raises(ValueError, match="sense"):
        await service.add_term(GlossaryTerm(name="C++", definition="Another language."))
    assert (await service.get_term("term:c")).definition == "The language."


async def test_respelling_the_same_name_is_an_update(service):
    await service.add_term(GlossaryTerm(name="Fast Lane", definition="x"))
    await service.add_term(GlossaryTerm(name="fast-lane", definition="y"))
    assert (await service.get_term("term:fast-lane")).definition == "y"


@pytest.mark.parametrize(("first", "second"), [("Año", "Ano"), ("Sábana", "sabana"), ("がき", "かき")])
async def test_names_differing_only_by_accents_do_not_overwrite(service, first, second):
    """Term ids fold accents and voiced marks; distinct spellings must collide loudly, not overwrite."""
    await service.add_term(GlossaryTerm(name=first, definition="first"))
    with pytest.raises(ValueError, match="sense"):
        await service.add_term(GlossaryTerm(name=second, definition="second"))
    assert (await service.list_terms())[0].definition == "first"


async def test_promote_gap_onto_existing_term_keeps_its_fields(service):
    await service.add_term(
        GlossaryTerm(name="Lane", definition="old", body="Long.", aliases=["track"]), source_file="my-lane.md"
    )
    await service.record_gaps(["LN9"])

    term_id = await service.promote_gap("LN9", GlossaryTerm(name="Lane", definition="new", aliases=["LN9"]))

    term = await service.get_term(term_id)
    assert (term.definition, term.body, term.aliases) == ("new", "Long.", ["track", "LN9"])
    assert await service.list_term_sources() == {term_id: "my-lane.md"}
