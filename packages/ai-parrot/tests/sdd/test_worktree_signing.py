"""Real temporary Git tests for deferred commit signing (FEAT-1059, issue:debd8a961b52)."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest

from parrot.sdd.scripts import worktree_signing as signing
from parrot.sdd.scripts import worktree_sync


def _git(path: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(path), *args], text=True, capture_output=True, check=check)


def _git_version() -> tuple[int, int]:
    out = subprocess.run(["git", "--version"], text=True, capture_output=True).stdout.split()[2]
    major, minor = out.split(".")[:2]
    return int(major), int(minor)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    """(primary, feature, sibling) signed with a throwaway ssh key; the operator's Git config is isolated."""
    if shutil.which("ssh-keygen") is None or _git_version() < (2, 34):
        pytest.skip("needs ssh-keygen and git >= 2.34 for ssh commit signing")
    monkeypatch.delenv(worktree_sync.BACKEND_ENV, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    key = tmp_path / "signing_key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    settings = (
        ("user.name", "Signer"),
        ("user.email", "signer@example.invalid"),
        ("gpg.format", "ssh"),
        ("user.signingkey", str(key)),
        ("commit.gpgsign", "true"),
    )
    for name, value in settings:
        subprocess.run(["git", "config", "--global", name, value], check=True)
    # Bare origin + clone "primary" + commit + branch -M dev + push -u origin dev
    origin = tmp_path / "origin.git"
    primary = tmp_path / "primary"
    subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(origin), str(primary)], check=True, capture_output=True)
    _git(primary, "config", "user.email", "test@example.invalid")
    _git(primary, "config", "user.name", "Test User")
    (primary / "file.txt").write_text("base\n", encoding="utf-8")
    _git(primary, "add", "file.txt")
    _git(primary, "commit", "-m", "initial")
    _git(primary, "branch", "-M", "dev")
    _git(primary, "push", "-u", "origin", "dev")
    # Worktree add -b feat-FEAT-999-x <tmp>/feature dev and -b feat-FEAT-998-y <tmp>/sibling dev
    feature = tmp_path / "feature"
    sibling = tmp_path / "sibling"
    _git(primary, "worktree", "add", "-b", "feat-FEAT-999-x", str(feature), "dev")
    _git(primary, "worktree", "add", "-b", "feat-FEAT-998-y", str(sibling), "dev")
    return primary, feature, sibling


def test_defer_signing_noop_without_gpgsign(repo) -> None:
    """Unset commit.gpgsign globally -> None; config.worktree untouched (AC1)."""
    primary, feature, sibling = repo
    # Unset commit.gpgsign globally
    _git(primary, "config", "--global", "--unset", "commit.gpgsign")
    # Feature should read false (not set)
    assert not signing._effective_true(feature, "commit.gpgsign")
    # Defer should return None
    result = signing.defer_signing(feature)
    assert result is None
    # config.worktree should be untouched
    assert not signing._effective_true(feature, "commit.gpgsign")
    assert not signing._effective_true(feature, signing.SIGNING_DEFERRED_KEY)


def test_defer_signing_writes_only_worktree_config(repo) -> None:
    """Feature reads false + marker; primary and sibling read true; the common config gains only
    extensions.worktreeConfig; a second call returns "commit signing already deferred" (AC1)."""
    primary, feature, sibling = repo
    # Defer in feature
    result = signing.defer_signing(feature)
    assert result == "commit signing deferred"
    # Feature should read false
    assert not signing._effective_true(feature, "commit.gpgsign")
    # Marker should be set
    assert signing._effective_true(feature, signing.SIGNING_DEFERRED_KEY)
    # Primary and sibling should still read true
    assert signing._effective_true(primary, "commit.gpgsign")
    assert signing._effective_true(sibling, "commit.gpgsign")
    # Common config should have extensions.worktreeConfig
    assert signing._effective_true(primary, "extensions.worktreeConfig")
    # Second call should be idempotent
    result2 = signing.defer_signing(feature)
    assert result2 == "commit signing already deferred"


def test_defer_signing_refuses_primary_and_sandbox(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Primary -> SyncError exit_code 2; BACKEND_ENV set -> exit_code 5; nothing written."""
    primary, feature, sibling = repo
    # Primary should be refused
    with pytest.raises(worktree_sync.SyncError) as exc:
        signing.defer_signing(primary)
    assert exc.value.exit_code == worktree_sync.EXIT_TARGET
    assert "primary checkout" in str(exc.value)
    # Nothing should be written
    assert signing._effective_true(primary, "commit.gpgsign")
    assert not signing._effective_true(primary, signing.SIGNING_DEFERRED_KEY)
    # Sandbox should be refused
    monkeypatch.setenv(worktree_sync.BACKEND_ENV, "native")
    with pytest.raises(worktree_sync.SyncError) as exc:
        signing.defer_signing(feature)
    assert exc.value.exit_code == worktree_sync.EXIT_TRANSPORT
    assert "host operation" in str(exc.value)
    # Nothing should be written (gpgsign still true, marker not set)
    assert signing._effective_true(feature, "commit.gpgsign")
    assert not signing._effective_true(feature, signing.SIGNING_DEFERRED_KEY)


@pytest.mark.parametrize("key,value", [("core.bare", "true"), ("core.worktree", "/nonexistent")])
def test_defer_signing_refuses_unsafe_common_layout(repo, key: str, value: str) -> None:
    """A common core.bare/core.worktree -> exit_code 2 and the extension is never turned on."""
    primary, feature, _sibling = repo
    config = str(primary / ".git" / "config")
    _git(primary, "config", "--file", config, key, value)
    with pytest.raises(worktree_sync.SyncError) as exc:
        signing.defer_signing(feature)
    assert exc.value.exit_code == worktree_sync.EXIT_TARGET
    assert key in str(exc.value)
    proc = _git(primary, "config", "--file", config, "--get", "extensions.worktreeConfig", check=False)
    assert proc.returncode != 0


def test_partial_deferral_never_leaves_signing_off_without_marker(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed override write keeps signing on, and a retry completes the deferral."""
    _primary, feature, _sibling = repo
    real_set = signing._set

    def fail_override(wt: Path, *args: str) -> None:
        if "commit.gpgsign" in args:
            raise worktree_sync.SyncError(worktree_sync.EXIT_TARGET, "boom")
        real_set(wt, *args)

    monkeypatch.setattr(signing, "_set", fail_override)
    with pytest.raises(worktree_sync.SyncError):
        signing.defer_signing(feature)
    assert signing._effective_true(feature, "commit.gpgsign")
    monkeypatch.setattr(signing, "_set", real_set)
    assert signing.defer_signing(feature) == "commit signing deferred"
    assert signing._effective_true(feature, signing.SIGNING_DEFERRED_KEY)


def test_resign_rewrites_only_unpushed_commits(repo) -> None:
    """Defer; two commits + a --no-ff merge in feature; the pushed dev commit keeps its SHA; every new
    commit has a gpgsig header and the same tree/author/message; the merge keeps 2 parents; status clean;
    override and marker gone (AC3)."""
    primary, feature, sibling = repo
    # Defer signing
    signing.defer_signing(feature)
    # Make two commits in feature
    (feature / "file1.txt").write_text("file1\n", encoding="utf-8")
    _git(feature, "add", "file1.txt")
    _git(feature, "commit", "-m", "first")
    (feature / "file2.txt").write_text("file2\n", encoding="utf-8")
    _git(feature, "add", "file2.txt")
    _git(feature, "commit", "-m", "second")
    # Make a --no-ff merge
    _git(feature, "checkout", "-b", "merge-branch")
    (feature / "file3.txt").write_text("file3\n", encoding="utf-8")
    _git(feature, "add", "file3.txt")
    _git(feature, "commit", "-m", "merge commit")
    _git(feature, "checkout", "feat-FEAT-999-x")
    _git(feature, "merge", "--no-ff", "merge-branch", "-m", "merge")
    # Get the SHA of dev before any push
    dev_sha_before = _git(feature, "rev-parse", "dev").stdout.strip()
    # Push the dev branch to origin
    _git(feature, "push", "origin", "dev")
    # Verify dev SHA is unchanged after push
    dev_sha_after_push = _git(feature, "rev-parse", "dev").stdout.strip()
    assert dev_sha_after_push == dev_sha_before
    # Get the commits before re-sign
    old_commits = _git(feature, "rev-list", "HEAD").stdout.strip().splitlines()
    content = ("log", "--topo-order", "--format=%T%x00%an%x00%ae%x00%ad%x00%B%x00")
    content_before = _git(feature, *content).stdout
    # Re-sign (4 commits: first, second, merge-branch commit, merge commit)
    result = signing.resign_deferred_commits(feature)
    assert result == "re-signed 4 commit(s)"
    # Override and marker should be gone (worktree config entries removed)
    # Note: effective commit.gpgsign may still be true due to global config
    proc = _git(feature, "config", "--worktree", "--get", "commit.gpgsign", check=False)
    assert proc.returncode != 0  # Not set in worktree config
    proc = _git(feature, "config", "--worktree", "--get", signing.SIGNING_DEFERRED_KEY, check=False)
    assert proc.returncode != 0  # Not set in worktree config
    # Status should be clean
    status = _git(feature, "status", "--porcelain")
    assert status.returncode == 0
    assert not status.stdout.strip()
    # The dev commit should still be at the same SHA (it was pushed, not rewritten)
    dev_sha = _git(feature, "rev-parse", "dev").stdout.strip()
    assert dev_sha == dev_sha_before
    # All new commits should have gpgsig headers (check via cat-file)
    new_commits = _git(feature, "rev-list", "HEAD").stdout.strip().splitlines()
    for commit in new_commits:
        if commit not in old_commits:
            # This is a rewritten commit, should have gpgsig
            cat = _git(feature, "cat-file", "commit", commit)
            assert "gpgsig" in cat.stdout
    # Same trees, authors, author dates and messages
    assert _git(feature, *content).stdout == content_before
    # The merge commit should have 2 parents
    merge_commit = _git(feature, "rev-parse", "HEAD").stdout.strip()
    parents = _git(feature, "rev-list", "--parents", "-n", "1", merge_commit).stdout.strip().split()
    assert len(parents) == 3  # commit + 2 parents


def test_resign_noop_without_marker(repo) -> None:
    """No marker -> None and HEAD unchanged."""
    primary, feature, sibling = repo
    # Make a commit
    (feature / "file1.txt").write_text("file1\n", encoding="utf-8")
    _git(feature, "add", "file1.txt")
    _git(feature, "commit", "-m", "first")
    # Get HEAD before
    head_before = _git(feature, "rev-parse", "HEAD").stdout.strip()
    # Re-sign without marker
    result = signing.resign_deferred_commits(feature)
    assert result is None
    # HEAD should be unchanged
    head_after = _git(feature, "rev-parse", "HEAD").stdout.strip()
    assert head_after == head_before


def test_resign_failure_rewrites_nothing(repo) -> None:
    """Defer, commit, point user.signingkey at a missing file -> SyncError(2); HEAD, override and
    marker unchanged (AC4)."""
    primary, feature, sibling = repo
    # Defer signing
    signing.defer_signing(feature)
    # Make a commit
    (feature / "file1.txt").write_text("file1\n", encoding="utf-8")
    _git(feature, "add", "file1.txt")
    _git(feature, "commit", "-m", "first")
    # Get HEAD before
    head_before = _git(feature, "rev-parse", "HEAD").stdout.strip()
    # Point user.signingkey at a missing file
    _git(feature, "config", "user.signingkey", "/nonexistent/key")
    # Re-sign should fail
    with pytest.raises(worktree_sync.SyncError) as exc:
        signing.resign_deferred_commits(feature)
    assert exc.value.exit_code == worktree_sync.EXIT_TARGET
    # HEAD should be unchanged
    head_after = _git(feature, "rev-parse", "HEAD").stdout.strip()
    assert head_after == head_before
    # Override and marker should still be set (signing still deferred)
    assert not signing._effective_true(feature, "commit.gpgsign")
    assert signing._effective_true(feature, signing.SIGNING_DEFERRED_KEY)
