"""Tests for deterministic glossary matching."""

import importlib
import sys
from typing import Any

import pytest

import parrot.knowledge.wiki.glossary.matcher as matcher_module
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher, normalize_text


def _entry(
    term_id: str,
    name: str,
    aliases: list[str],
    case_sensitive: bool = False,
) -> dict[str, Any]:
    """Build a glossary bank entry for a matcher test."""
    return {
        "term_id": term_id,
        "name": name,
        "definition": f"def of {name}",
        "aliases": aliases,
        "case_sensitive": case_sensitive,
        "status": "active",
        "replaced_by": None,
        "related": [],
        "layer": "repo",
    }


@pytest.fixture
def bank() -> dict[str, Any]:
    """Return a bank covering exact, fuzzy and ambiguous aliases."""
    return {
        "schema_version": 1,
        "version": "1",
        "entries": [
            _entry("term:fast-lane", "Fast Lane", ["fast lane"]),
            _entry("term:lane.sdd", "Lane", ["lane"]),
            _entry("term:lane.road", "Lane", ["lane"]),
            _entry("term:sabana", "Sábana", ["sabana", "weekly sheet"]),
            _entry("term:t-roc", "T-ROC", ["T-ROC"], case_sensitive=True),
            _entry("term:repo", "Repo", ["repo"]),
            _entry("term:consolidated", "Consolidated report", ["consolidation"]),
        ],
    }


def test_exact_longest_match(bank: dict[str, Any]) -> None:
    """Prefer the longest alias while allowing later non-overlapping matches."""
    text = "Use the fast lane, not the slow lane"
    matcher = GlossaryMatcher(bank)

    matches = matcher.match(text)

    assert [match["alias"] for match in matches] == ["fast lane", "lane"]
    assert len(matches[1]["senses"]) == 2
    assert matcher.consumed_spans() == [match["span"] for match in matches]
    for match in matches:
        start, end = match["span"]
        assert text[start:end] == match["surface"]


def test_accents_and_case(bank: dict[str, Any]) -> None:
    """Strip accents for all aliases but preserve case for sensitive aliases."""
    assert GlossaryMatcher(bank).match("send la sábana")[0]["senses"][0]["term_id"] == "term:sabana"
    assert GlossaryMatcher(bank).match("ask T-ROC")[0]["alias"] == "T-ROC"
    assert GlossaryMatcher(bank).match("ask t-roc") == []


def test_fuzzy_thresholds(bank: dict[str, Any]) -> None:
    """Apply the fixed edit-distance thresholds by alias length."""
    assert GlossaryMatcher(bank).match("the repp is down") == []
    assert GlossaryMatcher(bank).match("la sabanna")[0]["lane"] == "fuzzy"
    assert GlossaryMatcher(bank).match("consolidatoin")[0]["lane"] == "fuzzy"
    five_character_bank = {"entries": [_entry("term:alpha", "Alpha", ["alpha"])]}
    assert GlossaryMatcher(five_character_bank).match("alphi") == []
    assert GlossaryMatcher(bank).match("ask T-RPC") == []


def test_fuzzy_tie_keeps_every_sense() -> None:
    """Keep bank-ordered senses from every alias tied at the closest distance."""
    bank = {
        "entries": [
            _entry("term:first", "First", ["abcdef"]),
            _entry("term:second", "Second", ["abcdeg"]),
        ]
    }

    match = GlossaryMatcher(bank).match("abcdeh")[0]

    assert match["alias"] == "abcdef"
    assert [sense["term_id"] for sense in match["senses"]] == ["term:first", "term:second"]


def test_fuzzy_disabled(bank: dict[str, Any]) -> None:
    """Skip approximate matching when the fuzzy lane is disabled."""
    assert GlossaryMatcher(bank, fuzzy=False).match("la sabanna") == []


def test_matcher_without_rapidfuzz(bank: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """Degrade to exact matching when rapidfuzz cannot be imported."""
    monkeypatch.setitem(sys.modules, "rapidfuzz", None)
    monkeypatch.setitem(sys.modules, "rapidfuzz.distance", None)

    assert GlossaryMatcher(bank).match("fast lane and sabanna")[0]["lane"] == "exact"
    assert [match["alias"] for match in GlossaryMatcher(bank).match("sabanna")] == []


def test_import_does_not_load_rapidfuzz(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the optional fuzzy dependency out of the module import path."""
    monkeypatch.delitem(sys.modules, "rapidfuzz.distance", raising=False)
    monkeypatch.delitem(sys.modules, "rapidfuzz", raising=False)

    importlib.reload(matcher_module)

    assert "rapidfuzz" not in sys.modules
    assert "rapidfuzz.distance" not in sys.modules


def test_input_cap(bank: dict[str, Any]) -> None:
    """Ignore aliases that begin after the maximum scanned character count."""
    text = "x" * matcher_module.MAX_INPUT_CHARS + " fast lane"

    assert GlossaryMatcher(bank).match(text) == []


def test_empty_bank_and_normalize_text() -> None:
    """Handle an empty bank and normalize punctuation, accents and whitespace."""
    assert GlossaryMatcher({}).match("fast lane") == []
    assert normalize_text("  Sábana, ¡Semanal! ") == "sabana semanal"
