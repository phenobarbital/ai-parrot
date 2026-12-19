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


#: packaged Jira command -> its repo source; the skills restate the commands for codex and agy (issue:760be221467e).
_JIRA_ASSETS = {
    "claude/commands/sdd-fromjira.md": ".claude/commands/sdd-fromjira.md",
    "agent/workflows/sdd-fromjira.md": ".agent/workflows/sdd-fromjira.md",
    "agents/skills/sdd-fromjira/SKILL.md": ".agents/skills/sdd-fromjira/SKILL.md",
    "claude/commands/sdd-tojira.md": ".claude/commands/sdd-tojira.md",
    "agent/workflows/sdd-tojira.md": ".agent/workflows/sdd-tojira.md",
    "agents/skills/sdd-tojira/SKILL.md": ".agents/skills/sdd-tojira/SKILL.md",
}
_REPO = Path(__file__).resolve().parents[4]
#: the project, component and custom fields of one Jira site that used to ship as defaults.
_SITE_DEFAULT = re.compile(r"\bNAV\b|Nav-AI|customfield_100(?:21|22|35)")
#: phrases each kind of Jira asset must keep: opt-in fields, read-only access, duplicate guard, confirmation.
_JIRA_REQUIRED = {
    "fromjira": ("--ac-field", "Do NOT modify the Jira ticket"),
    "skill fromjira": ("--ac-field", "Read-only on Jira"),
    "tojira": (
        "--project",
        "jira.project",
        "--component",
        "--ac-field",
        "Do NOT create duplicate tickets",
        "Wait for user choice",
        "Proceed? (y/N)",
    ),
    "skill tojira": ("--project", "jira.project", "--component", "--ac-field", "wait for the choice"),
}
_FROMJIRA = ("claude/commands/sdd-fromjira.md", "agent/workflows/sdd-fromjira.md")


def _require_jq() -> None:
    """Skip when `jq`, which the Jira snippets use to read JSON, is not installed."""
    if subprocess.run(["bash", "-c", "command -v jq"], capture_output=True).returncode:
        pytest.skip("jq is not installed")


def _bash_block(text: str, marker: str) -> str:
    """The shell lines from `marker` to the end of the fenced block that holds it."""
    start = text.index(marker)
    return text[start : text.index("```", start)]


#: every project a Jira write targets in /sdd-tojira: the resolved project, never a site key.
_PROJECT_REF = re.compile(r'project_key="([^"]*)"|"project": \{"key": "([^"]*)"\}|project = (\\"[^\\]*\\"|\S+)')


@pytest.mark.parametrize("source", sorted(_JIRA_ASSETS))
def test_portable_jira_commands(source: str) -> None:
    """Jira commands ship no site default, keep their duplicate and confirmation gates, and match their source."""
    text = (_ASSETS / source).read_text(encoding="utf-8")
    found = _SITE_DEFAULT.search(text)
    assert found is None, f"{source}: ships the site-specific Jira value {found and found[0]!r}"
    kind = ("skill " if source.endswith("SKILL.md") else "") + ("tojira" if "tojira" in source else "fromjira")
    missing = [phrase for phrase in _JIRA_REQUIRED[kind] if phrase not in text]
    assert not missing, f"{source}: missing {missing}"
    if kind == "tojira":
        preview = text[text.index("#### 1d. Announce mode") : text.index("### 2. Extract Spec Content")]
        assert "Proceed? (y/N)" in preview, "the preview no longer asks before writing to Jira"
        projects = {next(group for group in match.groups() if group) for match in _PROJECT_REF.finditer(text)}
        assert projects == {"<PROJECT>", '\\"<PROJECT>\\"'}, f"{source}: Jira writes target {projects}"
    assert text == (_REPO / _JIRA_ASSETS[source]).read_text(encoding="utf-8"), f"{source}: differs from its source"


@pytest.mark.parametrize(
    ("ticket", "explicit", "configured", "expected"),
    [
        ("", "MINE", "CONFIGURED", "MINE"),
        ("", "", "CONFIGURED", "CONFIGURED"),
        ("", "", None, None),
        ("", "MINE", None, "MINE"),
        ("", "   ", "CONFIGURED", "CONFIGURED"),
        ("", "", "   ", None),
        ("XYZ-123", "", None, "XYZ"),
        ("XYZ-123", "MINE", "CONFIGURED", "XYZ"),
    ],
)
@pytest.mark.parametrize("source", _TOJIRA)
def test_tojira_resolves_project_or_stops(
    source: str, ticket: str, explicit: str, configured: str | None, expected: str | None, tmp_path: Path
) -> None:
    """A known ticket keeps its project; else `--project` wins over `jira.project`; with neither, it stops."""
    _require_jq()
    snippet = _bash_block((_ASSETS / source).read_text(encoding="utf-8"), "# Resolve the target project")
    config = {"base_branch": "dev"} if configured is None else {"base_branch": "dev", "jira": {"project": configured}}
    (tmp_path / "sdd").mkdir()
    (tmp_path / "sdd/config.json").write_text(json.dumps(config), encoding="utf-8")
    script = f'set -u\nPROJECT_ARG="{explicit}"\nTICKET_KEY="{ticket}"\n{snippet}\necho "PROJECT=$PROJECT"\n'

    result = subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True)

    if expected is None:
        assert result.returncode != 0
        assert "No Jira project" in result.stderr
        assert "PROJECT=" not in result.stdout
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout.splitlines()[-1] == f"PROJECT={expected}"
        assert ("differs from XYZ-123" in result.stderr) == (ticket != "" and explicit != "")


_HTML_DESCRIPTION = (
    "<p>Intro, see the acceptance criteria below.</p><h2>Acceptance Criteria</h2>"
    "<ol><li>first</li><li>second</li></ol><h2>Notes</h2><p>out of scope</p>"
)


@pytest.mark.parametrize(
    ("ac_fields", "description", "expected"),
    [
        (None, _HTML_DESCRIPTION, "first\nsecond"),
        (None, "Acceptance Criteria:\n1. first\n2. second", "1. first\n2. second"),
        ("customfield_1", _HTML_DESCRIPTION, "from field"),
    ],
)
@pytest.mark.parametrize("source", _FROMJIRA)
def test_fromjira_reads_mapped_ac_field_or_description(
    source: str, ac_fields: str | None, description: str, expected: str
) -> None:
    """Acceptance criteria come from an explicit `--ac-field` only, else from the description's AC section."""
    if ac_fields:
        _require_jq()
    text = (_ASSETS / source).read_text(encoding="utf-8")
    rendering = _bash_block(text, "DESCRIPTION_TEXT=$(")
    extraction = _bash_block(text, 'AC=""')
    response = {"fields": {"customfield_1": "from field", "customfield_10021": "another site's field"}}
    env = {k: v for k, v in os.environ.items() if k != "AC_FIELDS"}
    env.update({"JIRA_RESPONSE": json.dumps(response), "RENDERED_DESC": description})
    if ac_fields is not None:
        env["AC_FIELDS"] = ac_fields
    script = f'set -u\n{rendering}\n{extraction}\nprintf "%s" "$AC"'

    result = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected
