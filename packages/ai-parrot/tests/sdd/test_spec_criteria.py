"""Keep raw Markdown and normalized outputs side by side to catch accidental line or digest drift."""

import json
from pathlib import Path

import pytest

from parrot.sdd.scripts.check_spec_criteria import CriteriaReport, canonical_id, main, parse_criteria

_TAIL = "## 6. Codebase Contract\n\nNothing here.\n"


def _spec(section: str, tail: str = _TAIL) -> str:
    """A minimal spec: a section 4 bullet that must never be read, section 5, then a tail."""
    return (
        "# Feature\n\n## 4. Tests\n\n- [ ] **AC9** outside section five\n\n## 5. Acceptance Criteria\n\n"
        + section
        + "\n"
        + tail
    )


def _codes(report: CriteriaReport) -> list[str]:
    return [finding.code for finding in report.findings]


def _line_of(text: str, needle: str) -> int:
    """1-based physical line of the first line containing ``needle``."""
    return next(index for index, line in enumerate(text.split("\n"), start=1) if needle in line)


def test_section_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fences, comments, continuations, repeated/missing §5, nested examples, adjacent headings and checked boxes."""
    section = "\n".join(
        [
            "- [x] **AC1** First statement",
            "```markdown",
            "- [ ] **AC7** fenced example",
            "```",
            "<!-- hidden draft",
            "- [ ] **AC8** commented out",
            "-->",
            "- [ ] AC2: continued statement",
            "  with an indented continuation",
            "### Nested example heading",
            "  - [ ] **AC6** indented nested example",
            "- [ ] AC-3 third statement",
        ]
    )
    spec = _spec(section, tail="# Next level-one heading\n\n- [ ] **AC99** after boundary\n")
    report = parse_criteria(spec)
    assert report.findings == []
    assert [row.id for row in report.criteria] == ["AC1", "AC2", "AC3"]
    assert [row.checked for row in report.criteria] == [True, False, False]
    assert report.criteria[1].text == "continued statement with an indented continuation"
    assert report.criteria[0].line == _line_of(spec, "**AC1**")
    assert report.criteria[2].line == _line_of(spec, "AC-3")
    assert report.digest is not None

    repeated = parse_criteria(spec + "\n## 5. Acceptance Criteria\n\n- [ ] **AC4** again\n")
    assert _codes(repeated) == ["section-repeated"]
    assert repeated.criteria == []
    assert repeated.digest is None

    missing = parse_criteria("# Feature\n\n## 4. Tests\n\n- [ ] **AC1** elsewhere\n")
    assert _codes(missing) == ["section-missing"]
    assert missing.digest is None

    adjacent = parse_criteria(_spec("", tail="## 6. Next\n"))
    assert _codes(adjacent) == ["criteria-empty"]
    assert adjacent.digest is None

    monkeypatch.chdir(tmp_path)
    (tmp_path / "valid.md").write_text(_spec("- [ ] **AC1** Only statement"), encoding="utf-8")
    (tmp_path / "invalid.md").write_text(_spec("- [ ] plain bullet"), encoding="utf-8")
    assert main(["valid.md"]) == 0
    assert main(["invalid.md"]) == 1
    assert main(["missing.md"]) == 2
    assert main(["."]) == 2  # a directory is unreadable, not a content finding


def test_criterion_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Alias collisions, zero and malformed IDs, placeholder codes, stable order/whitespace hash and changed statement."""
    assert canonical_id("AC1") == "AC1"
    assert canonical_id("AC-1") == "AC1"
    assert canonical_id("AC01") == "AC1"
    for bad in ["AC0", "AC-0", "AC00", "AC1a", "ac1", "AC", "AC-", "AC\u0661"]:
        with pytest.raises(ValueError):
            canonical_id(bad)

    collision = parse_criteria(_spec("- [ ] **AC1** first\n- [ ] AC-01 second"))
    assert _codes(collision) == ["criterion-duplicate-id"]
    assert collision.findings[0].id == "AC1"
    assert collision.digest is None

    zero = parse_criteria(_spec("- [ ] **AC0** zero identifier"))
    assert _codes(zero) == ["criterion-invalid-id"]
    assert zero.digest is None

    malformed = parse_criteria(_spec("- [ ] **AC1a** malformed identifier"))
    assert _codes(malformed) == ["criterion-invalid-id"]

    unnumbered = parse_criteria(_spec("- [ ] Plain statement without identifier"))
    assert _codes(unnumbered) == ["criterion-unnumbered"]

    empty_text = parse_criteria(_spec("- [ ] **AC4**"))
    assert _codes(empty_text) == ["criterion-empty-text"]

    placeholders = parse_criteria(_spec("- [ ] **AC5** Criterion N\n- [ ] **AC6** <criterion text>"))
    assert _codes(placeholders) == ["criterion-placeholder", "criterion-placeholder"]

    empty = parse_criteria(_spec("Prose only, no checkboxes."))
    assert _codes(empty) == ["criteria-empty"]

    reference = parse_criteria(_spec("- [ ] **AC1** Export  emits\n  a header\n- [ ] **AC2** Second statement"))
    alias = parse_criteria(_spec("- [X] AC02:   Second   statement\n- [ ] **AC-01** Export emits a header"))
    assert reference.findings == [] and alias.findings == []
    assert reference.digest == alias.digest
    assert [row.id for row in alias.criteria] == ["AC2", "AC1"]  # display order is kept
    assert [row.checked for row in alias.criteria] == [True, False]

    changed = parse_criteria(_spec("- [ ] **AC1** Export emits a footer\n- [ ] **AC2** Second statement"))
    assert changed.findings == []
    assert changed.digest != reference.digest

    monkeypatch.chdir(tmp_path)
    (tmp_path / "bad.md").write_bytes(b"\xff\xfe not utf-8 \xff")
    assert main(["bad.md"]) == 2


def test_cli_output_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Text and JSON modes on valid, invalid and unreadable specs return the documented exit codes."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ok.md").write_text(_spec("- [x] **AC1** Statement"), encoding="utf-8")
    (tmp_path / "bad.md").write_text(_spec("- [ ] **AC0** zero"), encoding="utf-8")

    assert main(["ok.md"]) == 0
    text_out = capsys.readouterr().out
    assert "AC1 [x] line" in text_out and "digest: " in text_out and "omitted" not in text_out

    assert main(["ok.md", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["criteria"][0]["id"] == "AC1" and payload["criteria"][0]["checked"] is True
    assert isinstance(payload["digest"], str) and len(payload["digest"]) == 64

    assert main(["bad.md", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["digest"] is None
    assert payload["findings"][0]["code"] == "criterion-invalid-id"

    assert main(["bad.md"]) == 1
    assert "digest: omitted" in capsys.readouterr().out

    assert main(["absent.md", "--json"]) == 2
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "line",
    ["- **AC2** second.", "* [ ] **AC2** second.", "- [] **AC2** second.", "-  [ ] **AC2** second.", "2. second."],
)
def test_mistyped_criterion_is_reported(line: str) -> None:
    """A list item that is not a well-formed checkbox is a finding, never silently dropped."""
    report = parse_criteria(f"## 5. Acceptance Criteria\n\n- [ ] **AC1** first.\n{line}\n")
    assert [finding.code for finding in report.findings] == ["criterion-unnumbered"]
    assert report.digest is None


def test_angle_brackets_in_code_spans_are_not_placeholders() -> None:
    """Backticked generics and CLI operands are ordinary criterion text."""
    report = parse_criteria("## 5. Acceptance Criteria\n\n- [ ] **AC1** `check <spec>` returns `list<str>`.\n")
    assert not report.findings
