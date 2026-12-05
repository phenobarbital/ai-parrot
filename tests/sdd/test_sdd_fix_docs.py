"""Docs parity for /sdd-fix (FEAT-572): the three SDD command tables list it and the lane section names both lanes."""

from __future__ import annotations

from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]  # tests/sdd/ → repo root; never the CWD
_TABLES = ("docs/sdd/WORKFLOW.md", "wiki/sdd-tooling/sdd/PLATFORM.md", "sdd/WORKFLOW.md")


@pytest.mark.parametrize("rel", _TABLES)
def test_command_table_lists_sdd_fix(rel: str) -> None:
    content = (_REPO_ROOT / rel).read_text(encoding="utf-8")
    assert "`/sdd-fix" in content, rel


def test_workflow_doc_has_fix_lane_section() -> None:
    content = (_REPO_ROOT / "docs/sdd/WORKFLOW.md").read_text(encoding="utf-8")
    assert "## Ledger-Driven Fix Lane" in content
    assert "Fast lane" in content
    assert "SDD lane" in content
    assert "plan-fix --json" in content
    assert "gh pr create --base dev" in content


def test_delegated_fix_lane_documented() -> None:
    """FEAT-965: the wiki page exists and the workflow docs point at the delegated lane."""
    page = (_REPO_ROOT / "wiki/sdd-tooling/sdd/delegated-fix-lane.md").read_text(encoding="utf-8")
    assert page.startswith("---\ntitle: Delegated fix lane\nsummary: ")
    for token in (
        "parrot sdd launch worker <KEY> --tmux --detach",
        "parrot sdd launch workers --json",
        "--inline",
        "fix_max_workers",
        "review_profile",
        "claim_actor",
        "not started (worker cap)",
        "launch pending",
    ):
        assert token in page, token
    workflow = (_REPO_ROOT / "docs/sdd/WORKFLOW.md").read_text(encoding="utf-8")
    assert "delegated-fix-lane" in workflow
    assert "--tmux --detach" in workflow
    assert "launch worker" in (_REPO_ROOT / "sdd/WORKFLOW.md").read_text(encoding="utf-8")
    groups = (_REPO_ROOT / "wiki/sdd-tooling/sdd/ledger-fix-groups.md").read_text(encoding="utf-8")
    assert "`execution_reason`" in groups
    assert "delegated-fix-lane.md" in groups
    assert '`"1"`' not in groups
