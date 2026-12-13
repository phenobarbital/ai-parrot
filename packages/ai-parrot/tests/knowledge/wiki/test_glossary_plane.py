"""Tests for the glossary SQLite plane and service."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest

from parrot.knowledge.wiki.glossary import service as service_module
from parrot.knowledge.wiki.glossary.bank import load_bank
from parrot.knowledge.wiki.glossary.markdown import import_terms, sync_from_source, write_through
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService, GlossaryWriteRefused
from parrot.knowledge.wiki.glossary.store import GlossaryStore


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


def _count_io(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count SQLite connections opened by glossary stores and bank rewrites."""
    counts = {"connections": 0, "bank_writes": 0}
    original_open = GlossaryStore._open
    original_write_bank = service_module.write_bank

    def counting_open(self: GlossaryStore, *, writable: bool):  # noqa: ANN202 — returns the async CM
        counts["connections"] += 1
        return original_open(self, writable=writable)

    def counting_write_bank(plane_dir: Path, bank: dict) -> Path:
        counts["bank_writes"] += 1
        return original_write_bank(plane_dir, bank)

    monkeypatch.setattr(GlossaryStore, "_open", counting_open)
    monkeypatch.setattr(service_module, "write_bank", counting_write_bank)
    return counts


@pytest.mark.parametrize("loader", ["sync", "import"])
async def test_bulk_load_cost_is_linear_with_one_bank_rebuild(service, tmp_path, monkeypatch, loader):
    """issue:2c84cdc1fd63 — N terms cost O(N) connections and one bank compile, not O(N^2)."""
    source = tmp_path / "terms"
    names = [f"Term {index:03d}" for index in range(40)]
    for name in names:
        write_through(GlossaryTerm(name=name, definition=f"Definition of {name}."), source)
    counts = _count_io(monkeypatch)

    if loader == "sync":
        upserted, removed, errors = await sync_from_source(service, source)
        assert (upserted, removed, errors) == (40, 0, [])
    else:
        assert await import_terms(service, source) == (40, [])

    assert counts["bank_writes"] == 1
    # Each term is one write transaction; the rest is a constant number of reads and the publish.
    assert counts["connections"] <= 40 + 10
    bank = load_bank(service.plane_dir)
    assert sorted(entry["name"] for entry in bank["entries"]) == names


async def test_batch_publishes_the_bank_even_when_the_block_fails(service):
    """A batch interrupted after a write still leaves a bank that holds the written term."""
    with pytest.raises(RuntimeError, match="interrupted"):
        async with service.batch():
            await service.add_term(GlossaryTerm(name="Kept", definition="Written before the failure."))
            raise RuntimeError("interrupted")
    assert [entry["term_id"] for entry in load_bank(service.plane_dir)["entries"]] == ["term:kept"]


async def test_concurrent_writers_never_publish_a_stale_bank(tmp_path, monkeypatch):
    """issue:93cc373810a4 — writers on one plane serialize through bank rewrite, so none is lost."""
    plane = tmp_path / "plane"
    original_version = GlossaryService.version
    compiles = 0

    async def slow_version(self: GlossaryService) -> str:
        # The first bank compile stalls between reading the terms and replacing bank.json. Unserialized,
        # it would publish last, with a bank compiled before the other writers' terms landed.
        nonlocal compiles
        compiles += 1
        if compiles == 1:
            await asyncio.sleep(0.3)
        return await original_version(self)

    monkeypatch.setattr(GlossaryService, "version", slow_version)
    writers = [GlossaryService.from_dir(plane, layer="shared", read_only=False) for _ in range(8)]
    await asyncio.gather(
        *(
            writer.add_term(GlossaryTerm(name=f"Concurrent {index}", definition="Written in parallel."))
            for index, writer in enumerate(writers)
        )
    )
    bank = load_bank(plane)
    assert sorted(entry["term_id"] for entry in bank["entries"]) == [f"term:concurrent-{index}" for index in range(8)]


def _main_and_worktree(tmp_path: Path) -> tuple[Path, Path]:
    """Create a repository with one commit and a linked worktree of it."""
    main = tmp_path / "main"
    worktree = tmp_path / "linked"
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    subprocess.run(["git", "-C", str(main), *identity, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", "-b", "linked", str(worktree)], check=True)
    return main, worktree


async def test_repo_plane_refuses_term_writes_from_a_linked_worktree(tmp_path):
    """issue:828ab6a0be83 — the repository plane is written from the main checkout only; reads work anywhere."""
    main, worktree = _main_and_worktree(tmp_path)
    from_worktree = GlossaryService.from_root(worktree)
    assert from_worktree.plane_dir == GlossaryService.from_root(main).plane_dir
    with pytest.raises(GlossaryWriteRefused, match="main checkout"):
        await from_worktree.add_term(GlossaryTerm(name="Lane", definition="x"))

    await GlossaryService.from_root(main).add_term(GlossaryTerm(name="Lane", definition="x"))
    with pytest.raises(GlossaryWriteRefused):
        await from_worktree.remove_term("term:lane")
    assert [term.name for term in await from_worktree.list_terms()] == ["Lane"]
    assert not (worktree / "wiki").exists()
