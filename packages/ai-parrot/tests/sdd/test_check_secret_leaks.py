"""Tests for the /sdd-done secret-leak check."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts import run_closeout_hooks
from parrot.sdd.scripts.check_secret_leaks import added_lines, load_secrets, main, published_patches

VALUE = "fake-jira-value-0001"
DB_PASSWORD = "fake-db-pw-0002"
PRIVATE_KEY = "-----BEGIN FAKE-----\nfakefakefakefakefakefakefake\n-----END FAKE-----\n"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _commit(repo: Path, name: str, text: str, message: str = "change") -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A linked worktree whose primary checkout holds a git-ignored env/."""
    primary = tmp_path / "primary"
    primary.mkdir()
    _git(primary, "init", "-b", "dev")
    for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
        _git(primary, "config", key, value)
    _commit(primary, ".gitignore", "env/\n")
    _commit(primary, "docs.md", "default is published-before-1\n")
    _git(primary, "update-ref", "refs/remotes/origin/dev", "HEAD")
    (primary / "env" / "prod").mkdir(parents=True)
    (primary / "env" / ".env").write_text(
        f"JIRA_API_TOKEN='{VALUE}'\nDB_URL=postgres://u:{DB_PASSWORD}@db/x\nHOSTNAME=plain-hostname\nDB_KEYSPACE=plain-keyspace\n"
        "SHORT_KEY=abc\nKNOWN_PASSWORD=published-before-1\nGOOGLE_KEY_FILE=env/google/key.json\n",
        encoding="utf-8",
    )
    (primary / "env" / "prod" / "sa.json").write_text(json.dumps({"private_key": PRIVATE_KEY}), encoding="utf-8")
    worktree = tmp_path / "wt"
    _git(primary, "worktree", "add", "-b", "feat", str(worktree), "origin/dev")
    return worktree


def _run(repo: Path) -> int:
    return main(["--worktree", str(repo), "--base", "origin/dev"])


def test_clean_branch_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Ordinary settings, short values and file references do not block."""
    _commit(repo, "a.py", "host = 'plain-hostname'\ns = 'plain-keyspace'\nk = 'abc'\np = 'env/google/key.json'\n")
    assert _run(repo) == 0
    assert "clean" in capsys.readouterr().out


@pytest.mark.parametrize(
    "text", [f"token = '{VALUE}'\n", f"dsn = 'x:{DB_PASSWORD}@y'\n", json.dumps({"k": PRIVATE_KEY}), PRIVATE_KEY]
)
def test_leak_blocks_without_printing_the_value(repo: Path, capsys: pytest.CaptureFixture[str], text: str) -> None:
    """A credential in a fixture blocks; the report names the setting only."""
    _commit(repo, "tests/fixture.txt", text)
    assert _run(repo) == 1
    output = "".join(capsys.readouterr())
    assert "tests/fixture.txt" in output
    assert not any(value in output for value in (VALUE, DB_PASSWORD, "fakefakefake"))


def test_leak_removed_by_a_later_commit_still_blocks(repo: Path) -> None:
    """The intermediate commit is pushed too."""
    _commit(repo, "a.log", VALUE)
    _commit(repo, "a.log", "clean")
    assert _run(repo) == 1


def test_added_lines_numbers_and_combined_patch() -> None:
    """Track result coordinates across files and multi-parent hunks."""
    patch = (
        'diff --git "a/old\\040name" "b/new\\040name"\n'
        '--- "a/old\\040name"\n+++ "b/new\\040name"\n'
        '@@ -1,2 +1,3 @@\n old\n-removed\n+++ header text\n+last\n'
        '@@ -8,0 +10,1 @@\n+later\n\\ No newline at end of file\n'
        'diff --git a/old b/renamed\nsimilarity index 100%\nrename from old\nrename to renamed\n'
        'diff --cc merge.txt\n--- a/merge.txt\n+++ b/merge.txt\n'
        '@@@ -1,2 -1,3 +1,3 @@@\n  context\n- old one\n -old two\n+ inherited\n++resolution\n'
    )
    assert list(added_lines(patch)) == [
        ("new name", 2, "++ header text"),
        ("new name", 3, "last"),
        ("new name", 10, "later"),
        ("merge.txt", 3, "resolution"),
    ]


def test_published_patches_visits_empty_and_reverted_commits(repo: Path) -> None:
    """Traversal visits every commit, including one with no patch."""
    _commit(repo, "temporary.txt", "transient\n")
    _git(repo, "rm", "temporary.txt")
    _git(repo, "commit", "-m", "remove")
    _git(repo, "commit", "--allow-empty", "-m", "empty")
    patches = list(published_patches(repo, "origin/dev"))
    assert len(patches) == 3
    assert patches[0][1] == ""
    assert any(("temporary.txt", 1, "transient") in list(added_lines(patch)) for _, patch in patches)
    with pytest.raises(RuntimeError):
        list(published_patches(repo, "origin/missing"))


def test_published_patches_rejects_shallow_history(repo: Path, tmp_path: Path) -> None:
    """Incomplete history must not be reported as a clean scan."""
    shallow = tmp_path / "shallow"
    _git(repo, "clone", "--depth=1", f"file://{repo}", str(shallow))
    with pytest.raises(RuntimeError, match="shallow"):
        list(published_patches(shallow, "HEAD"))


def test_leak_in_commit_message_blocks(repo: Path) -> None:
    """Messages are published, bullets included."""
    _commit(repo, "a.txt", "x", message=f"fix\n\n- used {VALUE}")
    assert _run(repo) == 1


def test_added_line_that_looks_like_a_diff_header_blocks(repo: Path) -> None:
    """Content starting with '++ ' is content, not a file header."""
    _commit(repo, "a.txt", f"++ {VALUE}\n")
    assert _run(repo) == 1


def test_leak_in_merge_resolution_blocks(repo: Path) -> None:
    """A value typed while resolving a conflict exists only in the merge commit."""
    _commit(repo, "c.txt", "ours\n")
    _git(repo, "checkout", "-b", "other", "origin/dev")
    _commit(repo, "c.txt", "theirs\n")
    _git(repo, "checkout", "feat")
    subprocess.run(["git", "-C", str(repo), "merge", "other"], check=False, capture_output=True)
    (repo / "c.txt").write_text(VALUE + "\n", encoding="utf-8")
    _git(repo, "commit", "-am", "merge")
    assert _run(repo) == 1


def test_value_already_in_base_is_reported_only(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A value the base already publishes is not a new leak."""
    _commit(repo, "a.txt", "published-before-1\n")
    assert _run(repo) == 0
    output = capsys.readouterr().out
    assert "1 matches already in" in output and "KNOWN_PASSWORD" not in output
    assert main(["--worktree", str(repo), "--base", "origin/dev", "--show-known"]) == 0
    assert "KNOWN_PASSWORD" in capsys.readouterr().out


def test_unknown_base_fails_closed(repo: Path) -> None:
    """A check that cannot run never reports clean."""
    assert main(["--worktree", str(repo), "--base", "origin/nope"]) == 2


def test_missing_env_is_skipped(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Without env/ there is nothing to compare, and the output says so."""
    env = repo.parent / "primary" / "env"
    env.rename(env.with_name("elsewhere"))
    assert _run(repo) == 0
    assert "skipped" in capsys.readouterr().out


def test_base_comes_from_the_hook_context(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The closeout dispatcher supplies the base branch."""
    context = tmp_path / "context.json"
    context.write_text(json.dumps({"base_branch": "dev"}), encoding="utf-8")
    monkeypatch.setenv("SDD_HOOK_CONTEXT", str(context))
    _commit(repo, "a.txt", VALUE)
    assert main(["--worktree", str(repo)]) == 1


def test_templates_are_not_secrets(tmp_path: Path) -> None:
    """Placeholder files are ignored."""
    env = tmp_path / "env"
    env.mkdir()
    (env / ".env.example").write_text("API_KEY=replace-me-please\n", encoding="utf-8")
    assert load_secrets(env) == ({}, 0)


def _dispatch(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """Run the real pre_pr dispatcher for ``repo``."""
    monkeypatch.setenv("SDD_HOOKS_ARTIFACT_ROOT", str(tmp_path / "hooks"))
    context = tmp_path / "context.json"
    context.write_text(
        json.dumps(
            {"feat_id": "FEAT-1", "spec_path": "s", "branch": "feat", "base_branch": "dev", "worktree": str(repo)}
        ),
        encoding="utf-8",
    )
    return run_closeout_hooks.main(["--event", "pre_pr", "--context", str(context), "--root", str(repo)])


def test_dispatcher_blocks_a_leak_without_configuration(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A repository with no hooks file is protected."""
    assert _dispatch(repo, tmp_path, monkeypatch) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["name"] == "secret-leaks"
    _commit(repo, "a.txt", VALUE)
    assert _dispatch(repo, tmp_path, monkeypatch) == 1
    assert VALUE not in capsys.readouterr().out


def test_repository_can_disable_the_check(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Opting out needs an explicit entry."""
    _commit(repo, "a.txt", VALUE)
    (repo / ".parrot").mkdir()
    (repo / ".parrot" / "sdd_hooks.toml").write_text(
        '[[hooks.pre_pr]]\nname = "secret-leaks"\nkind = "command"\nrun = "true"\nenabled = false\n', encoding="utf-8"
    )
    assert _dispatch(repo, tmp_path, monkeypatch) == 0
