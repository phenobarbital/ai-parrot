"""Publication and recovery tests using local Git repositories."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from parrot.sdd.jira_auto import JiraAutoConfigError, prepare


def _git(root: Path, *args: str) -> str:
    """Run a successful Git command in a temporary test repository."""
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return result.stdout


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    """Create a published primary checkout and a linked worktree."""
    remote = tmp_path / "remote.git"
    primary = tmp_path / "primary"
    _git(tmp_path, "init", "--bare", str(remote))
    _git(tmp_path, "clone", str(remote), str(primary))
    _git(primary, "config", "user.email", "test@example.invalid")
    _git(primary, "config", "user.name", "Test")
    (primary / "README.md").write_text("initial\n", encoding="utf-8")
    _git(primary, "add", "README.md")
    _git(primary, "commit", "-m", "initial")
    _git(primary, "branch", "-M", "dev")
    _git(primary, "push", "-u", "origin", "dev")
    worktree = tmp_path / "worktree"
    _git(primary, "worktree", "add", "-b", "feature", str(worktree), "dev")
    return primary, worktree


def _configure(primary: Path, value: object = True) -> None:
    """Configure automatic Jira publication in the primary checkout."""
    (primary / "sdd").mkdir(exist_ok=True)
    (primary / "sdd" / "config.json").write_text(
        json.dumps({"issue_tracker": "jira", "jira_host": "jira.example.invalid", "jira": {"project": "nav"}}),
        encoding="utf-8",
    )
    (primary / ".parrot").mkdir(exist_ok=True)
    (primary / ".parrot" / "config.json").write_text(json.dumps({"sdd_jira_auto_create": value}), encoding="utf-8")


def _spec(worktree: Path, slug: str, *, jira: str | None = None) -> Path:
    """Write one new direct spec source."""
    path = worktree / "sdd" / "specs" / f"{slug}.spec.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    jira_line = f"jira: {jira}\n" if jira else ""
    path.write_text(f"---\nfeature_id: FEAT-1\n{jira_line}---\n# {slug}\n", encoding="utf-8")
    return path


def _brief(worktree: Path, slug: str, source_type: str, reference: str) -> Path:
    """Write one standalone or ledger-sourced brief source."""
    path = worktree / "sdd" / "briefs" / f"{slug}.brief.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    ledger_fields = "ledger_issue: issue:abcdef123456\n" if source_type == "ledger" else ""
    path.write_text(
        "---\n"
        f"kind: brief\nslug: {slug}\nkey: {slug}\nbase_branch: dev\n"
        f"source:\n  type: {source_type}\n  ref: {reference}\n"
        f"jira_issue_key: null\n{ledger_fields}created: '2026-12-23'\n---\n# {slug}\n",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    ("work_kind", "setting", "expected"),
    [
        ("feature", {}, "Feature"),
        ("enhancement", {"feature_issue_type": "Story", "enhancement_issue_type": "Improvement"}, "Improvement"),
        ("hotfix", {"hotfix_issue_type": "Incident"}, "Incident"),
        ("feature", {"feature_issue_type": "Initiative"}, "Initiative"),
    ],
)
def test_prepare_publication(tmp_path: Path, work_kind: str, setting: dict[str, str], expected: str) -> None:
    """Check stable intent creation and every supported type mapping from a linked worktree."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    config = json.loads((primary / "sdd" / "config.json").read_text(encoding="utf-8"))
    config["jira"].update(setting)
    (primary / "sdd" / "config.json").write_text(json.dumps(config), encoding="utf-8")
    source = _spec(worktree, f"new-{work_kind}")

    intent = prepare(worktree, source, work_kind=work_kind)  # type: ignore[arg-type]

    assert intent is not None
    before = intent.read_bytes()
    assert json.loads(before) == {
        "identity": f"new-{work_kind}",
        "issue_type": expected,
        "namespace": "spec",
        "project": "NAV",
        "source": f"sdd/specs/new-{work_kind}.spec.md",
    }
    assert prepare(worktree, source, work_kind=work_kind) == intent  # type: ignore[arg-type]
    assert intent.read_bytes() == before


@pytest.mark.parametrize("value", [False, "true", 1])
def test_prepare_respects_or_rejects_strict_switch(tmp_path: Path, value: object) -> None:
    """False suppresses preparation and malformed setting values fail before any state write."""
    primary, worktree = _repo(tmp_path)
    _configure(primary, value)
    source = _spec(worktree, "switch")

    if value is False:
        assert prepare(worktree, source, work_kind="feature") is None
    else:
        with pytest.raises(JiraAutoConfigError, match="sdd_jira_auto_create"):
            prepare(worktree, source, work_kind="feature")
    assert not (worktree / "sdd" / "state").exists()


def test_prepare_defaults_when_local_switch_file_or_key_is_absent(tmp_path: Path) -> None:
    """A missing local switch file or missing switch key both retain the enabled default."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    (primary / ".parrot" / "config.json").unlink()
    assert prepare(worktree, _spec(worktree, "missing-file"), work_kind="feature") is not None

    (primary / ".parrot" / "config.json").write_text(json.dumps({"other": True}), encoding="utf-8")
    assert prepare(worktree, _spec(worktree, "missing-key"), work_kind="feature") is not None


def test_prepare_rejects_malformed_local_switch_file(tmp_path: Path) -> None:
    """Malformed local configuration identifies the automatic-publication setting before writing state."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    (primary / ".parrot" / "config.json").write_text("{not-json", encoding="utf-8")

    with pytest.raises(JiraAutoConfigError, match="sdd_jira_auto_create"):
        prepare(worktree, _spec(worktree, "malformed"), work_kind="feature")
    assert not (worktree / "sdd" / "state").exists()


def test_prepare_historical_and_adopted_sources(tmp_path: Path) -> None:
    """Historical paths remain ineligible while a Jira source records its adopted key."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    historical = _spec(worktree, "old")
    _git(worktree, "add", historical.relative_to(worktree).as_posix())
    _git(worktree, "commit", "-m", "historic source")
    assert prepare(worktree, historical, work_kind="feature") is None

    source = _spec(worktree, "from-jira", jira="NAV-42")
    intent = prepare(worktree, source, work_kind="feature")
    assert intent is not None
    assert json.loads(intent.read_text(encoding="utf-8"))["adopted_key"] == "NAV-42"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("**Jira**: NAV-6239", "NAV-6239"),
        ("**Jira**: [NAV-7712](https://jira.example.invalid/browse/NAV-7712)", "NAV-7712"),
        ("**Jira**: TBD", None),
        ("**Jira**: none", None),
        ("## Notes\n**Jira**: NAV-1", None),
    ],
)
def test_prepare_adopts_header_jira_line(tmp_path: Path, header: str, expected: str | None) -> None:
    """A spec header Jira line is adopted; placeholders, later prose and an empty field are not."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    source = _spec(worktree, "header-line")
    source.write_text(f"---\njira:\nbase_branch: dev\n---\n# Title\n\n{header}\n", encoding="utf-8")

    intent = prepare(worktree, source, work_kind="feature")

    assert intent is not None
    assert json.loads(intent.read_text(encoding="utf-8")).get("adopted_key") == expected


def test_prepare_rejects_renamed_and_recreated_historical_sources(tmp_path: Path) -> None:
    """A path rename or later recreation cannot turn an already published source into a new artifact."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    original = _spec(worktree, "old-name")
    _git(worktree, "add", original.relative_to(worktree).as_posix())
    _git(worktree, "commit", "-m", "original source")
    renamed = original.with_name("new-name.spec.md")
    _git(worktree, "mv", original.relative_to(worktree).as_posix(), renamed.relative_to(worktree).as_posix())
    _git(worktree, "commit", "-m", "rename source")
    assert prepare(worktree, renamed, work_kind="feature") is None

    recreated = _spec(worktree, "old-name")
    assert prepare(worktree, recreated, work_kind="feature") is None


def test_prepare_adopts_jira_briefs_and_skips_ledger_repairs(tmp_path: Path) -> None:
    """Jira briefs adopt their source key while ledger repair briefs leave group creation to the ledger producer."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)

    jira_intent = prepare(worktree, _brief(worktree, "hotfix-brief", "jira", "NAV-77"), work_kind="hotfix")
    assert jira_intent is not None
    assert json.loads(jira_intent.read_text(encoding="utf-8"))["adopted_key"] == "NAV-77"
    repair = _brief(worktree, "repair-brief", "ledger", "issue:abcdef123456")
    assert prepare(worktree, repair, work_kind="hotfix") is None
