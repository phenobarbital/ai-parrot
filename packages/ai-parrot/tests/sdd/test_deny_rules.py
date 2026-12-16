"""Over-broad ``Read(...)`` deny rules: detection, narrowing, doctor check and installer flag."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from parrot.sdd import deny_rules
from parrot.self_ import doctor

BROAD = "Read(**/credentials*)"


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A git repo with a credentials module, a secrets file, a venv holding ``redis/credentials.py``."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    root = tmp_path / "repo"
    (root / "src" / "auth").mkdir(parents=True)
    (root / "src" / "auth" / "credentials.py").write_text("X = 1\n", encoding="utf-8")
    (root / "src" / "auth" / "credentials_utils.py").write_text("Y = 1\n", encoding="utf-8")
    (root / "README.md").write_text("hi\n", encoding="utf-8")
    site = root / ".venv" / "lib" / "python3.12" / "site-packages"
    (site / "redis").mkdir(parents=True)
    (site / "redis" / "credentials.py").write_text("", encoding="utf-8")
    (site / "redis" / "client.py").write_text("", encoding="utf-8")
    (site / "pkg" / "credentials").mkdir(parents=True)
    (site / "pkg" / "credentials" / "api.py").write_text("", encoding="utf-8")
    (root / ".gitignore").write_text(".venv/\n.claude/settings.local.json\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    return root


def _settings(root: Path, deny: list[str], name: str = "settings.local.json") -> Path:
    path = root / ".claude" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"permissions": {"allow": ["Bash(ls:*)"], "deny": deny}}), encoding="utf-8")
    return path


def _scan(root: Path) -> list[deny_rules.DenyRuleFinding]:
    return deny_rules.scan_deny_rules(root, venvs=[root / ".venv"])


def test_broad_rule_is_found_with_what_it_hides(repo: Path) -> None:
    """The rule is reported with the tracked sources and installed modules it hides, package dirs included."""
    _settings(repo, [BROAD, "Read(./secrets/**)", "Bash(rm:*)"])
    (finding,) = _scan(repo)
    assert finding.rule == BROAD and finding.hides_code
    assert finding.tracked == ["src/auth/credentials.py", "src/auth/credentials_utils.py"]
    assert finding.modules == ["pkg/credentials/api.py", "redis/credentials.py"]
    assert "redis/credentials.py" in finding.describe() or "pkg/credentials/api.py" in finding.describe()


def test_replacement_is_strictly_narrower_and_hides_nothing(repo: Path) -> None:
    """The bare ``**/credentials`` form is dropped (it still hides a package dir); data suffixes are kept."""
    _settings(repo, [BROAD])
    (finding,) = _scan(repo)
    assert finding.replacement is not None
    assert "Read(**/credentials)" not in finding.replacement
    assert "Read(**/credentials.json)" in finding.replacement
    _settings(repo, finding.replacement)
    assert _scan(repo) == []


def test_precise_and_missing_settings_yield_nothing(repo: Path) -> None:
    """No settings, malformed settings and rules that hide nothing are all clean."""
    assert _scan(repo) == []
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text("{not json", encoding="utf-8")
    _settings(repo, ["Read(**/credentials.json)", "Read(~/.aws/credentials)", 7])  # type: ignore[list-item]
    assert _scan(repo) == []


def test_dotfile_family_is_reported_without_auto_fix(repo: Path) -> None:
    """``.env*`` hiding a tracked ``.env.example`` is reported, never narrowed automatically, and is not code."""
    (repo / ".env.example").write_text("A=\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", ".env.example"], check=True)
    _settings(repo, ["Read(**/.env*)"])
    (finding,) = _scan(repo)
    assert finding.tracked == [".env.example"] and finding.replacement is None and not finding.hides_code
    assert "by hand" in finding.remedy()


def test_user_global_rule_is_reported_but_never_written(repo: Path) -> None:
    """A rule in ~/.claude/settings.json is found; narrowing leaves that file untouched."""
    user = Path.home() / ".claude" / "settings.json"
    user.parent.mkdir(parents=True)
    user.write_text(json.dumps({"permissions": {"deny": [BROAD]}}), encoding="utf-8")
    before = user.read_text(encoding="utf-8")
    findings = deny_rules.scan_deny_rules(repo, venvs=[repo / ".venv"])
    assert [f.settings for f in findings] == [user]
    actions = deny_rules.narrow_deny_rules(repo, findings)
    assert actions[0].startswith("warning:") and user.read_text(encoding="utf-8") == before


def test_narrow_rewrites_only_the_rule(repo: Path) -> None:
    """The rule is replaced in place (duplicates collapsed); every other key and rule survives."""
    path = _settings(repo, ["Bash(rm:*)", BROAD, "Read(./secrets/**)", BROAD])
    findings = _scan(repo)
    actions = deny_rules.narrow_deny_rules(repo, findings)
    data = json.loads(path.read_text(encoding="utf-8"))
    deny = data["permissions"]["deny"]
    assert BROAD not in deny and deny[0] == "Bash(rm:*)" and deny[-1] == "Read(./secrets/**)"
    assert deny[1:-1] == findings[0].replacement
    assert data["permissions"]["allow"] == ["Bash(ls:*)"]
    assert not actions[0].startswith("warning:") and _scan(repo) == []


def test_doctor_check_severity_follows_sandbox_mode(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hidden code fails doctor under the native sandbox and is informational in legacy mode."""
    monkeypatch.setattr(deny_rules, "default_venvs", lambda root: [root / ".venv"])
    assert doctor._check_deny_rules(repo)[0].ok
    _settings(repo, [BROAD])
    monkeypatch.setenv("PARROT_SDD_SANDBOX_MODE", "required")
    (check,) = doctor._check_deny_rules(repo)
    assert not check.ok and not check.informational and "--fix-deny-rules" in check.fix
    monkeypatch.setenv("PARROT_SDD_SANDBOX_MODE", "legacy")
    (check,) = doctor._check_deny_rules(repo)
    assert not check.ok and check.informational and "native sandbox" in check.detail


def test_install_review_warns_and_narrows_only_on_consent(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without consent the rule is only reported; --fix-deny-rules narrows it; dry-run writes nothing."""
    import click

    from parrot.sdd import cli as sdd_cli

    monkeypatch.setattr(deny_rules, "default_venvs", lambda root: [root / ".venv"])
    path = _settings(repo, [BROAD])
    original = path.read_text(encoding="utf-8")

    @click.command()
    @click.option("--fix/--no-fix", default=None)
    @click.option("--dry-run", is_flag=True)
    def review(fix: bool | None, dry_run: bool) -> None:
        sdd_cli._review_deny_rules(repo, fix=fix, dry_run=dry_run)

    runner = CliRunner()
    result = runner.invoke(review, [])  # CliRunner stdin is not a terminal: no prompt, no change
    assert result.exit_code == 0 and BROAD in result.output and "left unchanged" in result.output
    assert path.read_text(encoding="utf-8") == original
    result = runner.invoke(review, ["--fix", "--dry-run"])
    assert "plan: narrow" in result.output and path.read_text(encoding="utf-8") == original
    result = runner.invoke(review, ["--no-fix"])
    assert "left unchanged" not in result.output and path.read_text(encoding="utf-8") == original
    result = runner.invoke(review, ["--fix"])
    assert result.exit_code == 0 and "narrowed to" in result.output
    assert BROAD not in json.loads(path.read_text(encoding="utf-8"))["permissions"]["deny"]
