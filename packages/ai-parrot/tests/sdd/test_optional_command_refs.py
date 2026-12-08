"""FEAT-992 M4: shipped assets never run a slash command a foreign repository lacks (issue:dc01a1e828f3)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

_ASSETS = Path(__file__).resolve().parents[2] / "src/parrot/sdd/_assets"
#: packaged autopilot -> where its host installs a slash command named ``{}``.
_AUTOPILOTS = {
    "claude/agents/sdd-autopilot.md": ".claude/commands/{}.md",
    "agents/agents/sdd-autopilot/agent.md": ".agent/workflows/{}.md",
}
_TOJIRA = ("claude/commands/sdd-tojira.md", "agent/workflows/sdd-tojira.md")
_SLASH_CALL = re.compile(r'-p "/(?P<cmd>[a-z][a-z0-9-]*)')
_GUARD_WINDOW = 4


def _targets() -> set[str]:
    """Install targets of every packaged asset."""
    manifest = json.loads((_ASSETS / "manifest.json").read_text(encoding="utf-8"))
    return {entry["target"] for entry in manifest["assets"]}


@pytest.mark.parametrize("source", sorted(_AUTOPILOTS))
def test_autopilot_slash_calls_are_shipped_or_guarded(source: str) -> None:
    """Every `-p "/<cmd>` call runs a shipped command, or sits behind a `-f <command file>` guard."""
    lines = (_ASSETS / source).read_text(encoding="utf-8").splitlines()
    shipped = _targets()
    calls = [(i, m["cmd"]) for i, line in enumerate(lines) if (m := _SLASH_CALL.search(line))]
    assert any(cmd == "pr-review" for _, cmd in calls), f"{source}: no /pr-review call left to check"
    for i, cmd in calls:
        path = _AUTOPILOTS[source].format(cmd)
        if path in shipped:
            continue
        window = "\n".join(lines[max(0, i - _GUARD_WINDOW) : i])
        assert f"-f {path}" in window, f"{source}:{i + 1}: unshipped /{cmd} runs without a `-f {path}` guard"


@pytest.mark.parametrize("source", sorted(_AUTOPILOTS))
def test_autopilot_reports_pr_review_status(source: str) -> None:
    """Stage 6 reports the recorded `$PR_REVIEW`, not a guess from `$JIRA_KEY`."""
    text = (_ASSETS / source).read_text(encoding="utf-8")
    assert "Jira review: $PR_REVIEW" in text
    assert '$([ -n "$JIRA_KEY" ]' not in text
    assert 'PR_REVIEW="⏭ skipped (/pr-review not installed)"' in text


@pytest.mark.parametrize("source", _TOJIRA)
def test_tojira_calls_pr_review_optional(source: str) -> None:
    """`/sdd-tojira` does not present `/pr-review` as an installed command."""
    text = (_ASSETS / source).read_text(encoding="utf-8")
    assert "`/pr-review` (optional; `parrot sdd install` does not ship it)" in text


def test_pr_review_is_not_shipped() -> None:
    """The premise of the guards: no host receives a `/pr-review` command."""
    assert not {t for t in _targets() if "pr-review" in t}
