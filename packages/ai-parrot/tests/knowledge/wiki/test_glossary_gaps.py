"""Tests for glossary gap candidate extraction and persistence."""

from datetime import datetime, timedelta, timezone

import pytest

from parrot.knowledge.wiki.glossary.gaps import GAP_RETENTION_DAYS, MAX_GAPS_PER_TEXT, jargon_candidates
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService


def test_jargon_candidates_shapes_and_consumed_spans() -> None:
    """Candidate extraction recognises jargon shapes but skips matched text."""
    text = 'ask TROC about SalesBoard q4_close and "la sábana grande" today'
    assert jargon_candidates(text, []) == ["TROC", "SalesBoard", "q4_close", "la sábana grande"]
    start = text.index("TROC")
    assert "TROC" not in jargon_candidates(text, [(start, start + 4)])
    assert jargon_candidates("T-ROC KPI2 iPlan ordinary words", []) == ["T-ROC", "KPI2", "iPlan"]
    assert jargon_candidates("“curly phrase” and 'single phrase'", []) == ["curly phrase", "single phrase"]


def test_jargon_candidates_are_deduplicated_and_capped() -> None:
    """Repeated candidates are de-duplicated and the result remains bounded."""
    text = " ".join(["TROC", *[f"KPI{index}" for index in range(MAX_GAPS_PER_TEXT + 2)], "TROC"])
    candidates = jargon_candidates(text, [])
    assert candidates[0] == "TROC"
    assert len(candidates) == MAX_GAPS_PER_TEXT


@pytest.fixture
def service(tmp_path):
    """Return a writable isolated glossary plane."""
    return GlossaryService.from_dir(tmp_path / "plane", read_only=False)


@pytest.mark.asyncio
async def test_gap_record_dismiss_purge_and_ordering(service: GlossaryService) -> None:
    """Gaps increment, dismissed rows stay hidden, and stale open rows purge."""
    assert await service.list_gaps() == []
    assert await service.record_gaps(["TROC", "KPI2"]) == 2
    assert await service.record_gaps(["TROC"]) == 1
    gaps = await service.list_gaps()
    assert [(gap.token, gap.count) for gap in gaps] == [("TROC", 2), ("KPI2", 1)]
    assert await service.dismiss_gap("KPI2")
    assert await service.record_gaps(["KPI2"]) == 0
    assert [gap.token for gap in await service.list_gaps()] == ["TROC"]
    future = datetime.now(timezone.utc) + timedelta(days=GAP_RETENTION_DAYS + 1)
    assert await service.purge_gaps(now=future) == 1


@pytest.mark.asyncio
async def test_promote_gap_adds_alias_and_removes_gap(service: GlossaryService) -> None:
    """Promoting a gap adds its token as an alias and removes the queue row."""
    await service.record_gaps(["TROC"])
    term_id = await service.promote_gap("TROC", GlossaryTerm(name="T-ROC", definition="The company."))
    term = await service.get_term(term_id)
    assert term is not None
    assert "TROC" in term.aliases
    assert await service.list_gaps() == []


def test_apostrophes_are_not_quotes():
    assert jargon_candidates("don't touch John's file, it's mine", []) == []
    assert jargon_candidates("what is 'the weekly sheet' here", []) == ["the weekly sheet"]
