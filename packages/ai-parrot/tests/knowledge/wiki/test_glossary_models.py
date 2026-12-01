import pytest

from parrot.knowledge.wiki.glossary.models import GlossaryTerm, page_to_term, term_id_for, term_to_page


def test_term_id_rule():
    assert term_id_for("Fast Lane") == "term:fast-lane"
    assert term_id_for("Lane", "sdd") == "term:lane.sdd"
    assert term_id_for("Sábana") == "term:sabana"
    with pytest.raises(ValueError):
        term_id_for("!!!")
    with pytest.raises(ValueError):
        term_id_for("Lane", "Bad Sense")


def test_term_page_roundtrip():
    term = GlossaryTerm(
        name="Lane",
        sense="sdd",
        definition="An SDD execution path.",
        body="Long.",
        aliases=["lanes"],
        language="en",
        status="deprecated",
        case_sensitive=True,
        replaced_by="term:fast-lane",
        related=["term:fast-lane"],
        defines=["file:a.py"],
    )
    page = term_to_page(term, asserted_by="tester")
    assert page.category == "term" and page.concept_id == "term:lane.sdd"
    assert page_to_term(page.model_dump(), page.attrs) == term


def test_page_to_term_rejects_other_categories():
    with pytest.raises(ValueError):
        page_to_term({"concept_id": "x", "category": "concept", "title": "x", "summary": "x"}, {})
