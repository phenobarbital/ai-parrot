"""Brief contract parity across Claude, Codex, and Antigravity."""

from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_CLAUDE = _ROOT / ".claude/commands/sdd-brief.md"
_CODEX = _ROOT / ".agents/skills/sdd-brief/SKILL.md"
_AGY = _ROOT / ".agent/workflows/sdd-brief.md"
_SHARED_TOKENS = (
    "--brief-key",
    "parrot sdd worktree ensure",
    "Ledger-sourced briefs always base on the configured base_branch; --base-branch <hotfix_base> is refused.",
    "path:line",
)
_LAUNCHER = _ROOT / "packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py"
_AGY_REFUSAL = "network domain restrictions are not supported with --host google"
_AGY_FALLBACK_RULE = (
    f"If the launcher refuses with `{_AGY_REFUSAL}`, no agy worker was started:\n"
    "run the same command once without `--host google`. That starts a Claude worker, whose sandbox enforces the "
    "configured\ndomains; report that a Claude worker is building, and treat a failure of that launch like any other "
    "launch failure.\nNever remove or override the configured domains to get an agy worker."
)


def test_frontmatter_name_is_sdd_brief() -> None:
    lines = _CODEX.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    assert "name: sdd-brief" in lines[1:4]


def test_shared_tokens_in_both_twins() -> None:
    claude = _CLAUDE.read_text(encoding="utf-8")
    codex = _CODEX.read_text(encoding="utf-8")
    for token in _SHARED_TOKENS:
        assert token in claude, token
        assert token in codex, token


def test_twin_has_no_manual_worktree_or_id_reservation() -> None:
    codex = _CODEX.read_text(encoding="utf-8")
    assert "git worktree add" not in codex
    assert "reserve_ids" not in codex


def test_agy_preserves_full_procedure_with_native_handoff() -> None:
    """Only metadata, the two launch commands (``--host google``, FEAT-991) and the fallback rule differ for agy."""
    original = _CLAUDE.read_text(encoding="utf-8")
    expected = original.replace(
        "```bash\nparrot sdd launch worker <KEY> --tmux --detach\n```",
        "```bash\nparrot sdd launch worker <KEY> --host google --tmux --detach\n```",
    ).replace(
        "`parrot sdd launch worker <KEY> --tmux --detach`,",
        "`parrot sdd launch worker <KEY> --host google --tmux --detach`,",
    )
    assert expected != original
    agy = _AGY.read_text(encoding="utf-8")
    assert agy.startswith("---\ndescription:")
    assert agy.count(_AGY_FALLBACK_RULE) == 1
    assert agy.split("---\n", 2)[2].lstrip("\n").replace(_AGY_FALLBACK_RULE + "\n\n", "") == expected
    assert "claude --agent" not in agy
    assert "Open <wt> in agy" not in agy
    assert "parrot sdd launch worker <KEY> --host google --tmux --detach" in agy


def test_agy_fallback_matches_the_launcher_refusal() -> None:
    """The text agy keys the Claude fallback on must still be what the launcher raises."""
    assert _AGY_REFUSAL in _LAUNCHER.read_text(encoding="utf-8")


def test_codex_handoff_stays_in_codex() -> None:
    """The skill must override the canonical procedure's Claude launch."""
    codex = _CODEX.read_text(encoding="utf-8")
    assert "claude --agent" not in codex
    assert "Use the sdd-worker agent to implement <KEY>." in codex
    assert "$sdd-done <KEY>" in codex
