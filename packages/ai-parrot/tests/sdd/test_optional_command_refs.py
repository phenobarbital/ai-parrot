"""FEAT-992 M4: shipped assets never run a slash command a foreign repository lacks (issue:dc01a1e828f3)."""

from __future__ import annotations

import json
import os
import re
import subprocess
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
_GUARD_WINDOW = 3
#: autopilot -> the CLI its Stage 5 runs; the test below executes that stage with a stub of it.
_STAGE5 = {"agents/agents/sdd-autopilot/agent.md": "agy", "claude/agents/sdd-autopilot.md": "claude"}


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
        window = [line.strip() for line in lines[max(0, i - _GUARD_WINDOW) : i]]
        # The negated test plus its `else`, so an inverted guard does not pass.
        guarded = f"elif [[ ! -f {path} ]]; then" in window and "else" in window
        assert guarded, f"{source}:{i + 1}: unshipped /{cmd} runs without a `! -f {path}` guard"


@pytest.mark.parametrize("exit_code", [0, 1])
@pytest.mark.parametrize("source", sorted(_STAGE5))
def test_autopilot_stage5_reads_own_spec_and_reports_failure(source: str, exit_code: int, tmp_path: Path) -> None:
    """Stage 5 takes the Jira key from this feature's spec only, and a failed `/pr-review` is not a pass."""
    text = (_ASSETS / source).read_text(encoding="utf-8")
    spec_line = next(line for line in text.splitlines() if line.startswith("SPEC_FILE="))
    stage = text[text.index("# Extract Jira key") : text.index('echo "Jira AC review: $PR_REVIEW"')]
    for number, key in ((1, "OTHER-1"), (2, "MINE-2")):
        spec = tmp_path / f"sdd/specs/f{number}.spec.md"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_text(f"jira: {key}\n# Feature {number}\n", encoding="utf-8")
        index = tmp_path / f"sdd/tasks/index/f{number}.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps({"feature_id": f"FEAT-00{number}", "spec": f"sdd/specs/f{number}.spec.md"}))
    command = tmp_path / _AUTOPILOTS[source].format("pr-review")
    command.parent.mkdir(parents=True)
    command.write_text("stub\n")
    (tmp_path / ".autopilot").mkdir()
    stub = tmp_path / "bin" / _STAGE5[source]
    stub.parent.mkdir()
    stub.write_text(f"#!/bin/sh\nexit {exit_code}\n")
    stub.chmod(0o755)
    script = f'FEAT_ID=FEAT-002\nPR_URL=url\n{spec_line}\n{stage}\necho "$JIRA_KEY|$PR_REVIEW"\n'

    env = {**os.environ, "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}
    result = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, check=True)

    key, status = result.stdout.splitlines()[-1].split("|")
    assert key == "MINE-2"
    assert status.startswith("✅" if exit_code == 0 else "❌ failed")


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
