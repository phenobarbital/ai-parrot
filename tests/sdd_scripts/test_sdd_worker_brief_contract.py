"""sdd-worker twins carry the FEAT-698 brief lane — TASK-4434.

Contract tests for FEAT-965 light review profile and --kind lint.
"""

from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_MD_TWINS = (".claude/agents/sdd-worker.md", ".agents/agents/sdd-worker/agent.md", ".agent/agents/sdd-worker/agent.md")


def test_light_profile_documented_on_every_twin() -> None:
    """AC9: every twin reads review_profile and documents the light branch; model stays sonnet."""
    for twin_path in _MD_TWINS:
        content = (_ROOT / twin_path).read_text()
        # Profile read in §1b
        assert "review_profile" in content, f"{twin_path}: missing review_profile"
        # Light profile branch documented
        assert "light profile" in content.lower(), f"{twin_path}: missing light profile documentation"

    # Codex twin
    codex_path = _ROOT / ".codex/agents/sdd-worker.toml"
    codex_content = codex_path.read_text()
    assert "review_profile" in codex_content, ".codex/agents/sdd-worker.toml: missing review_profile"
    assert "light" in codex_content, ".codex/agents/sdd-worker.toml: missing light profile"

    # Model stays sonnet
    claude_worker = (_ROOT / ".claude/agents/sdd-worker.md").read_text()
    assert "model: sonnet" in claude_worker, ".claude/agents/sdd-worker.md: model should stay sonnet"


def test_lint_kind_on_every_ledger_open_list() -> None:
    """G7: the --kind list includes lint wherever it is spelled."""
    expected_kind_list = "bug|tech_debt|feature_gap|vulnerability|lint"
    for twin_path in _MD_TWINS:
        content = (_ROOT / twin_path).read_text()
        assert expected_kind_list in content, f"{twin_path}: missing lint in --kind list"


def test_uncommitted_coder_delivery_goes_to_coder_merge() -> None:
    """Orchestrating twins must merge an uncommitted delivery instead of stopping to ask (FEAT-587)."""
    for twin_path in (".claude/agents/sdd-worker.md", ".agents/agents/sdd-worker/agent.md"):
        content = " ".join((_ROOT / twin_path).read_text().split())
        assert "Uncommitted coder files are a normal delivery, never a blocker." in content, twin_path
        assert "commits the task's declared files itself before merging" in content, twin_path
