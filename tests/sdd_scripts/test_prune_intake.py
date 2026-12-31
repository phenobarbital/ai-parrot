"""Tests for scripts/sdd/prune_intake.py (FEAT-577, spec §4 Module 9)."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts.sdd.prune_intake import claim_daily_slot, find_stale, main, prune

_REPO_ROOT = Path(__file__).resolve().parents[2]
_NOW = datetime(2026, 9, 19, 12, 0, tzinfo=timezone.utc)
_INTAKE = Path(".parrot/research/.intake")
_STAMP = Path(".git/sdd-intake-prune.stamp")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run Git in a synthetic repository."""
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _linked_checkout(primary: Path, linked: Path) -> Path:
    """Initialize a primary checkout and add a detached linked checkout."""
    primary.mkdir()
    _git(primary, "init", "--template=")
    _git(
        primary,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "--allow-empty",
        "--no-gpg-sign",
        "-m",
        "Initial commit",
    )
    _git(primary, "worktree", "add", "--detach", str(linked))
    return linked


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """Create the exact primary intake path in a temporary Git repository."""
    _git(tmp_path, "init", "--template=")
    intake = tmp_path / _INTAKE
    intake.mkdir(parents=True)
    return intake


def _run(root: Path, name: str, age_days: float | None) -> Path:
    """Create a staged run whose intake.json updated_at is ``age_days`` old (None ⇒ no intake.json)."""
    d = root / name
    d.mkdir()
    if age_days is not None:
        ts = (_NOW - timedelta(days=age_days)).isoformat()
        (d / "intake.json").write_text(json.dumps({"updated_at": ts}), encoding="utf-8")
    return d


def test_find_stale_uses_updated_at(root: Path, tmp_path: Path) -> None:
    stale_run = _run(root, "feat-x-RUN1", 11)
    fresh_run = _run(root, "feat-y-RUN2", 3)
    stale = find_stale(root, now=_NOW, repo_root=tmp_path)
    assert [s.path for s in stale] == [stale_run]
    assert stale[0].age_source == "updated_at"
    assert stale[0].age_days == pytest.approx(11.0, abs=0.01)
    assert fresh_run.exists()


def test_find_stale_falls_back_to_mtime(root: Path, tmp_path: Path) -> None:
    d = _run(root, "feat-z-RUN3", None)
    old_time = (_NOW - timedelta(days=15)).timestamp()
    os.utime(d, (old_time, old_time))
    stale = find_stale(root, now=_NOW, repo_root=tmp_path)
    assert len(stale) == 1
    assert stale[0].path == d
    assert stale[0].age_source == "mtime"
    assert stale[0].age_days == pytest.approx(15.0, abs=0.01)


def test_prune_dry_run_deletes_nothing(root: Path, tmp_path: Path) -> None:
    stale_run = _run(root, "feat-a-RUN1", 20)
    result = prune(root, apply=False, now=_NOW, repo_root=tmp_path)
    assert len(result) == 1
    assert stale_run.exists()


def test_prune_apply_deletes_only_stale_children(root: Path, tmp_path: Path) -> None:
    stale_run = _run(root, "feat-a-RUN1", 20)
    fresh_run = _run(root, "feat-b-RUN2", 1)
    root_file = root / "not-a-dir.txt"
    root_file.write_text("keep me", encoding="utf-8")

    target = root / "outside-target"
    target.mkdir()
    symlinked = root / "feat-c-RUN3"
    symlinked.symlink_to(target, target_is_directory=True)

    result = prune(root, apply=True, now=_NOW, repo_root=tmp_path)

    assert [r.path for r in result] == [stale_run]
    assert not stale_run.exists()
    assert fresh_run.exists()
    assert root_file.exists()
    assert symlinked.is_symlink()
    assert target.exists()


def test_prune_rejects_unsafe_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _git(tmp_path, "init", "--template=")
    monkeypatch.chdir(tmp_path)
    unsafe_root = tmp_path / "not-intake"
    unsafe_root.mkdir()
    with pytest.raises(ValueError):
        prune(unsafe_root, apply=True)
    assert unsafe_root.exists()

    exit_code = main(["--root", str(unsafe_root), "--apply"])
    assert exit_code == 2
    assert unsafe_root.exists()


def test_prune_rejects_correctly_suffixed_root_outside_repo(tmp_path: Path) -> None:
    """Refuse an intake lookalike outside the caller's repository."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--template=")
    outside_root = tmp_path / "elsewhere" / _INTAKE
    outside_root.mkdir(parents=True)
    stale_run = _run(outside_root, "feat-x-RUN1", 20)

    with pytest.raises(ValueError):
        find_stale(outside_root, now=_NOW, repo_root=repo)
    with pytest.raises(ValueError):
        prune(outside_root, apply=True, now=_NOW, repo_root=repo)
    assert stale_run.exists()


def test_prune_missing_root_is_noop(tmp_path: Path) -> None:
    """A valid but absent intake path creates no state or stamp."""
    _git(tmp_path, "init", "--template=")
    missing_root = tmp_path / _INTAKE
    assert find_stale(missing_root, repo_root=tmp_path) == []
    assert prune(missing_root, apply=True, repo_root=tmp_path) == []
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.chdir(tmp_path)
        assert main(["--daily", "--apply"]) == 0
        assert main(["--daily", "--apply", "--root", str(_INTAKE)]) == 0
    assert not (tmp_path / ".parrot").exists()
    assert not (tmp_path / _STAMP).exists()


def test_prune_from_linked_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both worktrees use one stamp and stale direct children only."""
    primary = tmp_path / "primary"
    linked = _linked_checkout(primary, tmp_path / "linked")
    nested = linked / "subdirectory"
    nested.mkdir()
    intake = primary / _INTAKE
    intake.mkdir(parents=True)
    sibling = _run(intake.parent, "other-research", None)
    stale = _run(intake, "stale", None)
    fresh = _run(intake, "fresh", None)
    nested_run = _run(fresh, "old-nested", None)
    symlink = intake / "symlink"
    symlink.symlink_to(sibling, target_is_directory=True)
    scratch = linked / "artifacts/private/scratch"
    scratch.mkdir(parents=True)
    for path in (stale, nested_run, sibling, scratch):
        os.utime(path, (1, 1))

    monkeypatch.chdir(nested)
    assert main([]) == 0
    assert stale.exists()
    stamp = primary / _STAMP
    assert not stamp.exists()
    assert main(["--daily", "--apply"]) == 0
    assert not stale.exists()
    assert stamp.is_file()
    stamped_at = stamp.stat().st_mtime_ns
    assert not (linked / _INTAKE).exists()
    assert symlink.is_symlink()
    assert all(path.is_dir() for path in (fresh, nested_run, sibling, scratch))

    later_run = _run(intake, "later", None)
    os.utime(later_run, (1, 1))
    assert main(["--daily", "--apply"]) == 0
    monkeypatch.chdir(primary)
    assert main(["--daily", "--apply", "--root", str(_INTAKE)]) == 0
    assert later_run.exists()
    assert stamp.stat().st_mtime_ns == stamped_at


def test_prune_requires_exact_primary_intake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No stamp or deletion for an invalid path."""
    primary = tmp_path / "primary"
    linked = _linked_checkout(primary, tmp_path / "linked")
    lookalike = primary / "nested" / _INTAKE
    linked_intake = linked / _INTAKE
    unversioned = tmp_path / "unversioned"
    bogus_intake = unversioned / _INTAKE
    primary_intake = primary / _INTAKE
    for path in (lookalike, linked_intake, bogus_intake, primary_intake):
        path.mkdir(parents=True)
        staged = _run(path, "old-run", None)
        os.utime(staged, (1, 1))
    alias = primary / "intake-alias"
    alias.symlink_to(primary_intake, target_is_directory=True)
    stamp = primary / _STAMP
    monkeypatch.chdir(linked)
    for path in (lookalike, linked_intake, alias, primary / "missing" / _INTAKE):
        assert main(["--daily", "--apply", "--root", str(path)]) == 2
        assert not stamp.exists()
    assert (lookalike / "old-run").is_dir()
    assert (linked_intake / "old-run").is_dir()
    assert (primary_intake / "old-run").is_dir()

    monkeypatch.chdir(unversioned)
    assert main(["--daily", "--apply"]) == 2
    (unversioned / ".git").mkdir()
    assert main(["--daily", "--apply", "--root", str(bogus_intake), "--stamp", str(stamp)]) == 2
    with pytest.raises(ValueError):
        prune(bogus_intake, apply=True, now=_NOW, repo_root=unversioned)
    assert (bogus_intake / "old-run").is_dir()
    assert not stamp.exists()


@pytest.mark.parametrize("component", [".parrot", ".parrot/research", _INTAKE])
@pytest.mark.parametrize("dangling", [False, True])
def test_prune_rejects_redirected_intake_components(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, component: str | Path, dangling: bool
) -> None:
    """Check every intake component, including dangling links."""
    _git(tmp_path, "init", "--template=")
    monkeypatch.chdir(tmp_path)
    root = tmp_path / _INTAKE
    redirected = tmp_path / component
    redirected.parent.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "redirect-target"
    redirected.symlink_to(target, target_is_directory=True)
    target_intake = target / root.relative_to(redirected)
    if not dangling:
        target_intake.mkdir(parents=True)
        stale = _run(target_intake, "old-run", None)
        os.utime(stale, (1, 1))
    assert main(["--daily", "--apply"]) == 2
    assert main(["--daily", "--apply", "--root", str(root)]) == 2
    assert not (tmp_path / _STAMP).exists()
    assert redirected.is_symlink()
    if dangling:
        assert not target.exists()
    else:
        assert stale.is_dir()


def test_daily_gate_skips_within_24h(tmp_path: Path) -> None:
    stamp = tmp_path / "stamp" / "sdd-intake-prune.stamp"
    stamp.parent.mkdir(parents=True)
    stamp.touch()
    recent = (_NOW - timedelta(hours=1)).timestamp()
    os.utime(stamp, (recent, recent))
    assert claim_daily_slot(stamp, now=_NOW) is False


def test_daily_gate_first_run_creates_stamp(tmp_path: Path) -> None:
    stamp = tmp_path / "stamp" / "sdd-intake-prune.stamp"
    assert not stamp.exists()
    assert claim_daily_slot(stamp, now=_NOW) is True
    assert stamp.exists()
    mtime = datetime.fromtimestamp(stamp.stat().st_mtime, tz=timezone.utc)
    assert mtime == _NOW

    # A second claim right after should be denied (within 24h of the stamp we just wrote).
    assert claim_daily_slot(stamp, now=_NOW + timedelta(hours=1)) is False
    # But after 24h it should be claimable again.
    assert claim_daily_slot(stamp, now=_NOW + timedelta(hours=25)) is True


def test_gitignore_ignores_intake_staging() -> None:
    """Git ignores intake staging and checkout-local scratch."""
    paths = [
        str(_INTAKE / "sample/intake.json"),
        "artifacts/private/sample/scratch.txt",
        "sdd/state/.intake/sample/intake.json",
    ]
    assert _git(_REPO_ROOT, "check-ignore", "--no-index", "--", *paths).stdout.splitlines() == paths


def test_sdd_status_stays_read_only() -> None:
    command_doc = (_REPO_ROOT / ".claude" / "commands" / "sdd-status.md").read_text(encoding="utf-8")
    workflow_doc = (_REPO_ROOT / ".agent" / "workflows" / "sdd-status.md").read_text(encoding="utf-8")
    assert "prune_intake" not in command_doc
    assert "prune_intake" not in workflow_doc
