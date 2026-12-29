"""Contract: sdd/templates/brief.md stays parseable as BriefMeta — FEAT-698 / TASK-4428."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from scripts.sdd.brief_meta import BriefMeta, parse_brief

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TEMPLATE = _REPO_ROOT / "sdd/templates/brief.md"
_SECTIONS = (
    "## Problem",
    "## Root cause",
    "## Research findings",
    "## Decisions",
    "## Fix plan",
    "## Validation commands",
)


def test_template_sections_present() -> None:
    """The brief template retains every implementer-facing section."""
    text = _TEMPLATE.read_text(encoding="utf-8")
    for heading in _SECTIONS:
        assert heading in text, f"brief template lost section {heading!r}"


def test_filled_template_parses(tmp_path: Path) -> None:
    """Replacing every template token produces valid brief metadata."""
    replacements = {
        "<slug>": "demo-fix",
        "<key>": "cs-224",
        "<base_branch>": "main",
        "<source_type>": "code-scanning",
        "<source_ref>": '"224"',
        "<source_url>": "null",
        "<created>": '"2026-10-17T00:00:00+00:00"',
        "<Title>": "Demo fix",
        "<KEY>": "cs-224",
    }
    text = _TEMPLATE.read_text(encoding="utf-8")
    for placeholder, value in replacements.items():
        text = text.replace(placeholder, value)

    document = tmp_path / "demo-fix.brief.md"
    document.write_text(text, encoding="utf-8")

    assert parse_brief(document).feature_id == "BRIEF-cs-224"


def test_template_has_no_type_key() -> None:
    """Brief frontmatter never uses FlowMeta's top-level ``type`` key."""
    text = _TEMPLATE.read_text(encoding="utf-8")
    frontmatter = text.split("---", 2)[1]

    assert not any(line.startswith("type:") for line in frontmatter.splitlines())


def test_template_carries_group_keys() -> None:
    """FEAT-965: the template declares ledger_issues and claim_actor."""
    frontmatter = _TEMPLATE.read_text(encoding="utf-8").split("---", 2)[1]

    assert "ledger_issues: []" in frontmatter
    assert "claim_actor: null" in frontmatter


def _meta(**extra: object) -> dict[str, object]:
    """Minimal valid brief frontmatter, plus ``extra`` keys."""
    return {
        "kind": "brief",
        "slug": "demo-fix",
        "key": "abc123",
        "base_branch": "dev",
        "source": {"type": "text", "ref": "demo"},
        "created": "2026-12-29",
        **extra,
    }


def test_brief_lane_defaults_to_brief() -> None:
    """FEAT-1092 AC3: frontmatter without ``lane`` keeps the regular brief path."""
    meta = BriefMeta.model_validate(_meta())
    assert meta.lane == "brief"
    assert meta.brief_path == "sdd/briefs/demo-fix.brief.md"


def test_brief_lane_plan_moves_the_document_path() -> None:
    """FEAT-1092 AC3: ``lane: plan`` only changes the document path."""
    meta = BriefMeta.model_validate(_meta(lane="plan"))
    assert meta.brief_path == "sdd/briefs/demo-fix.plan.md"
    assert meta.index_path == "sdd/briefs/demo-fix.index.json"


def test_brief_lane_rejects_unknown() -> None:
    """FEAT-1092 AC3: any other lane fails validation."""
    with pytest.raises(ValidationError):
        BriefMeta.model_validate(_meta(lane="other"))
