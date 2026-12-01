"""Tests for transport-neutral glossary operations."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.operations import (
    GLOSSARY_OPERATIONS,
    GlossaryAddInput,
    GlossaryDefineInput,
    GlossaryGapsInput,
    GlossaryListInput,
    GlossaryResolveInput,
    glossary_preamble,
    op_glossary_add,
    op_glossary_define,
    op_glossary_gaps,
    op_glossary_list,
    op_glossary_resolve,
)
from parrot.knowledge.wiki.glossary.service import GlossaryService


@pytest.fixture
async def service(tmp_path):
    """Return a writable glossary plane containing one full definition."""
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    await svc.add_term(
        GlossaryTerm(
            name="Sábana",
            definition="Weekly report.",
            body="Long body.",
            aliases=["weekly sheet"],
        )
    )
    return svc


def test_operation_registry():
    """The registry exposes the complete fixed glossary operation surface."""
    assert set(GLOSSARY_OPERATIONS) == {
        "glossary_define",
        "glossary_resolve",
        "glossary_list",
        "glossary_add",
        "glossary_gaps",
    }
    assert GLOSSARY_OPERATIONS["glossary_define"][0] is GlossaryDefineInput
    assert GLOSSARY_OPERATIONS["glossary_resolve"][0] is GlossaryResolveInput
    assert GLOSSARY_OPERATIONS["glossary_list"][0] is GlossaryListInput
    assert GLOSSARY_OPERATIONS["glossary_add"][0] is GlossaryAddInput
    assert GLOSSARY_OPERATIONS["glossary_gaps"][0] is GlossaryGapsInput


async def test_define_and_unknown(service):
    """Alias lookups return full definitions while missing terms are errors."""
    result = await op_glossary_define(service, GlossaryDefineInput(term="weekly sheet"))
    assert "Long body." in result.text
    assert result.data is not None
    assert result.data["terms"][0]["name"] == "Sábana"
    assert not result.is_error
    assert (await op_glossary_define(service, GlossaryDefineInput(term="nope"))).is_error


async def test_resolve(service):
    """Text resolution returns both a rendered block and stable term identifiers."""
    result = await op_glossary_resolve(service, GlossaryResolveInput(text="send la sabana"))
    assert "<glossary>" in result.text
    assert result.data == {
        "matches": [
            {
                "surface": "sabana",
                "alias": "sabana",
                "lane": "exact",
                "term_ids": ["term:sabana"],
            }
        ]
    }


async def test_add_writes_through(tmp_path):
    """Adding through the operation persists both plane and tracked source term."""
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    svc.source_dir = tmp_path / "wiki" / "glossary"
    result = await op_glossary_add(svc, GlossaryAddInput(name="Fast Lane", definition="Quick path."))
    assert result.data == {"term_id": "term:fast-lane"}
    assert (svc.source_dir / "fast-lane.md").exists()
    assert await svc.list_term_sources() == {"term:fast-lane": "fast-lane.md"}


async def test_list_and_gaps(service):
    """List and gap operations return their text representations and data payloads."""
    listed = await op_glossary_list(service, GlossaryListInput())
    assert listed.text == "term:sabana — Sábana: Weekly report."
    assert listed.data == {"terms": ["term:sabana"]}
    invalid = await op_glossary_list(service, GlossaryListInput(status="unknown"))
    assert invalid.is_error

    await service.record_gaps(["jargon", "jargon"])
    gaps = await op_glossary_gaps(service, GlossaryGapsInput())
    assert gaps.text.startswith("jargon ×2 (last ")
    assert gaps.data is not None
    assert gaps.data["gaps"][0]["token"] == "jargon"


async def test_preamble(service, tmp_path):
    """The synchronous preamble is silent for absent planes and renders known terms."""
    assert glossary_preamble(None, "la sabana", budget_tokens=4000) == ""
    assert glossary_preamble(tmp_path / "missing", "la sabana", budget_tokens=4000) == ""
    assert "glossary_define" in glossary_preamble(service.plane_dir, "la sabana", budget_tokens=4000)
    assert glossary_preamble(service.plane_dir, "nothing here", budget_tokens=4000) == ""


def test_glossary_exports_are_lazy():
    """Importing the package alone does not load models or the SQLite store."""
    code = (
        "import sys\n"
        "import parrot.knowledge.wiki.glossary\n"
        "print('parrot.knowledge.wiki.glossary.models' in sys.modules)\n"
        "print('parrot.knowledge.wiki.glossary.store' in sys.modules)\n"
    )
    source_root = Path(__file__).resolve().parents[4] / "ai-parrot" / "src"
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        check=True,
        text=True,
        env={"PYTHONPATH": str(source_root)},
    )
    assert result.stdout.splitlines() == ["False", "False"]

    from parrot.knowledge.wiki.glossary import GlossaryService, GlossaryTerm as ExportedGlossaryTerm, GlossaryView

    assert GlossaryService is not None
    assert GlossaryView is not None
    assert ExportedGlossaryTerm is GlossaryTerm


async def test_add_on_existing_term_changes_only_supplied_fields(tmp_path):
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    await svc.add_term(
        GlossaryTerm(name="Lane", definition="old", body="Long.", aliases=["track"], status="deprecated")
    )

    result = await op_glossary_add(svc, GlossaryAddInput(name="Lane", definition="new"))

    assert not result.is_error
    term = await svc.get_term("term:lane")
    assert (term.definition, term.body, term.aliases, term.status) == ("new", "Long.", ["track"], "deprecated")


async def test_add_operation_keeps_the_content_of_an_unbuilt_term_file(tmp_path):
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    svc.source_dir = tmp_path / "wiki" / "glossary"
    svc.source_dir.mkdir(parents=True)
    source = svc.source_dir / "kpi.md"
    source.write_text("---\nname: KPI\naliases: [kpis]\n---\nOld.\n\nLong explanation.\n", encoding="utf-8")

    result = await op_glossary_add(svc, GlossaryAddInput(name="KPI", definition="New."))

    assert not result.is_error
    text = source.read_text(encoding="utf-8")
    assert "New." in text and "kpis" in text and "Long explanation." in text


async def test_add_operation_writes_a_hand_named_term_file_in_place(tmp_path):
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    svc.source_dir = tmp_path / "wiki" / "glossary"
    svc.source_dir.mkdir(parents=True)
    source = svc.source_dir / "key-metric.md"
    source.write_text("---\nname: KPI\naliases: [kpis]\n---\nOld.\n", encoding="utf-8")

    result = await op_glossary_add(svc, GlossaryAddInput(name="KPI", definition="New."))

    assert not result.is_error
    assert sorted(path.name for path in svc.source_dir.iterdir()) == ["key-metric.md"]
    assert "New." in source.read_text(encoding="utf-8")
    assert await svc.list_term_sources() == {"term:kpi": "key-metric.md"}


@pytest.mark.parametrize(
    ("definition", "expected"),
    [
        ("one\n\ntwo", "definition: must be a single paragraph; put the rest in the body"),
        ("x" * 401, "definition: String should have at most 400 characters"),
    ],
)
async def test_add_reports_the_validation_reason(service, definition, expected):
    """A tool sees the reason, not the "1 validation error for GlossaryTerm" header."""
    result = await op_glossary_add(service, GlossaryAddInput(name="Lane", definition=definition))

    assert result.is_error
    assert result.text == expected
