"""Tests for scripts/sdd/install_hooks.py (FEAT-577, spec §4 Module 11)."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.sdd import install_hooks as install_hooks_mod
from scripts.sdd.install_hooks import (
    HOOK_EVENTS,
    MARKER_BEGIN,
    MARKER_END,
    PRIVACY_MARKER_BEGIN,
    PRIVACY_MARKER_END,
    install,
    main,
    primary_checkout,
    render_block,
    render_privacy_block,
    uninstall,
)

_PRIVACY = {"begin": PRIVACY_MARKER_BEGIN, "end": PRIVACY_MARKER_END}
_PACKAGE_SRC = Path(__file__).resolve().parents[2] / "packages" / "ai-parrot" / "src"
_TERM = "Zorblax"

_WIKI_BLOCK = (
    "# >>> parrot-wiki post-commit >>>\n"
    "wikitoolkit upsert --changed --quiet >/dev/null 2>&1 || true\n"
    "# <<< parrot-wiki post-commit <<<\n"
)


@pytest.fixture
def hooks(tmp_path: Path) -> Path:
    d = tmp_path / "hooks"
    d.mkdir()
    return d


@pytest.fixture
def block(tmp_path: Path) -> str:
    return render_block("/usr/bin/python3", tmp_path)


def test_install_creates_missing_hooks(hooks: Path, block: str) -> None:
    """Test that install creates missing hooks with shebang, marker, and executable permissions."""
    installed_paths = install(hooks, block)
    assert len(installed_paths) == len(HOOK_EVENTS)

    for event in HOOK_EVENTS:
        hook_path = hooks / event
        assert hook_path.exists()
        content = hook_path.read_text(encoding="utf-8")
        assert content.startswith("#!/bin/sh\n")
        assert MARKER_BEGIN in content

        # Check executable permissions
        mode = hook_path.stat().st_mode
        assert bool(mode & stat.S_IXUSR)


def test_install_is_idempotent(hooks: Path, block: str) -> None:
    """Test that running install multiple times does not duplicate the block."""
    install(hooks, block)
    hook_path = hooks / HOOK_EVENTS[0]
    content_1 = hook_path.read_text(encoding="utf-8")

    # Run again
    install(hooks, block)
    content_2 = hook_path.read_text(encoding="utf-8")

    assert content_1 == content_2
    assert content_1.count(MARKER_BEGIN) == 1


def test_install_preserves_other_blocks(hooks: Path, block: str) -> None:
    """Test that other hook content is preserved byte-for-byte, and uninstall restores it."""
    hook_path = hooks / "post-commit"
    original_content = f"#!/bin/sh\n{_WIKI_BLOCK}"
    hook_path.write_text(original_content, encoding="utf-8")

    install(hooks, block, events=("post-commit",))

    content_after_install = hook_path.read_text(encoding="utf-8")
    assert _WIKI_BLOCK in content_after_install
    assert MARKER_BEGIN in content_after_install

    uninstall(hooks, events=("post-commit",))
    content_after_uninstall = hook_path.read_text(encoding="utf-8")
    assert content_after_uninstall == original_content


def test_uninstall_removes_only_its_block(hooks: Path, block: str) -> None:
    """Test that uninstall removes only the sdd-intake-prune block."""
    hook_path = hooks / "post-commit"
    original_content = f"#!/bin/sh\n{_WIKI_BLOCK}"
    hook_path.write_text(original_content, encoding="utf-8")

    install(hooks, block, events=("post-commit",))
    uninstall(hooks, events=("post-commit",))

    assert hook_path.read_text(encoding="utf-8") == original_content


def test_missing_hooks_dir_exits_2(tmp_path: Path) -> None:
    """Test that a missing hooks directory exits with 2 and prints a message naming core.hooksPath."""
    # Test install raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        install(tmp_path / "nonexistent_hooks", "some block")

    # Test main exits with 2 when hooks dir is missing
    # We initialize a git repo in a temp dir and configure core.hooksPath to a nonexistent path
    repo_dir = tmp_path / "test_repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=repo_dir, capture_output=True, check=True)

    nonexistent_hooks_path = repo_dir / "nonexistent_hooks_dir"
    subprocess.run(
        ["git", "config", "core.hooksPath", str(nonexistent_hooks_path)],
        cwd=repo_dir,
        capture_output=True,
        check=True,
    )

    # Run main with the repo-root pointing to our temp repo
    exit_code = main(["--repo-root", str(repo_dir)])
    assert exit_code == 2


def test_block_never_fails_git(block: str) -> None:
    """Test that the rendered block contains safety guards so it never fails git operations."""
    assert "[ -d .git ]" in block
    assert "--daily --apply" in block
    assert "-m parrot.sdd.scripts.prune_intake" in block
    assert "|| true" in block


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True)


def _init_repo(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(["init"], root)
    _git(["config", "user.email", "t@example.com"], root)
    _git(["config", "user.name", "t"], root)
    (root / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(["add", "seed.txt"], root)
    _git(["commit", "-m", "seed"], root)


def test_primary_checkout_normalizes_a_subdirectory(tmp_path: Path) -> None:
    """primary_checkout() resolves a subdirectory up to the checkout root."""
    repo = tmp_path / "repo"
    _init_repo(repo)
    nested = repo / "a" / "b"
    nested.mkdir(parents=True)

    assert primary_checkout(nested) == repo.resolve()


def test_primary_checkout_from_linked_worktree_returns_primary(tmp_path: Path) -> None:
    """From inside a linked worktree, primary_checkout() returns the PRIMARY checkout.

    The hooks directory is shared across worktrees, so baking the linked worktree's
    path into the block would point the hook at the wrong tree.
    """
    repo = tmp_path / "repo"
    _init_repo(repo)
    linked = tmp_path / "linked"
    _git(["worktree", "add", "-b", "wt", str(linked)], repo)

    assert linked.is_dir()
    assert primary_checkout(linked) == repo.resolve()


def test_rendered_block_cds_into_primary_checkout(tmp_path: Path) -> None:
    """main() run from a linked worktree installs a block pointing at the primary checkout."""
    repo = tmp_path / "repo"
    _init_repo(repo)
    linked = tmp_path / "linked"
    _git(["worktree", "add", "-b", "wt2", str(linked)], repo)

    assert main(["--repo-root", str(linked)]) == 0

    hook_text = (repo / ".git" / "hooks" / "post-commit").read_text(encoding="utf-8")
    assert f'cd "{repo.resolve()}"' in hook_text
    assert str(linked.resolve()) not in hook_text


def test_primary_checkout_falls_back_outside_a_repo(tmp_path: Path) -> None:
    """Outside a git repo, primary_checkout() falls back to the resolved input path."""
    plain = tmp_path / "plain"
    plain.mkdir()

    assert primary_checkout(plain) == plain.resolve()


def test_main_does_not_mask_unexpected_hooks_dir_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unexpected hooks_dir() error propagates instead of silently falling back."""
    repo = tmp_path / "repo"
    _init_repo(repo)

    def _boom(_: Path) -> Path:
        raise ValueError("unexpected")

    monkeypatch.setattr(install_hooks_mod, "hooks_dir", _boom)

    with pytest.raises(ValueError, match="unexpected"):
        main(["--repo-root", str(repo)])


def test_main_still_falls_back_on_expected_git_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A CalledProcessError/OSError from hooks_dir() still falls back to .git/hooks."""
    repo = tmp_path / "repo"
    _init_repo(repo)

    def _not_a_repo(_: Path) -> Path:
        raise subprocess.CalledProcessError(128, ["git", "rev-parse"])

    monkeypatch.setattr(install_hooks_mod, "hooks_dir", _not_a_repo)

    assert main(["--repo-root", str(repo)]) == 0
    assert (repo / ".git" / "hooks" / "post-commit").exists()


def test_privacy_block_coexists_with_other_blocks(hooks: Path, block: str) -> None:
    """Installing twice and uninstalling preserves unrelated bytes."""
    hook_path = hooks / "pre-commit"
    original = f"#!/usr/bin/env bash\r\n{_WIKI_BLOCK}printf 'no trailing newline'".encode()
    hook_path.write_bytes(original)
    privacy_block = render_privacy_block(sys.executable)

    for _ in range(2):
        install(hooks, privacy_block, ("pre-commit",), **_PRIVACY)
    installed = hook_path.read_bytes()

    shebang, _, rest = original.partition(b"\n")
    assert installed == shebang + b"\n" + privacy_block.encode() + rest

    install(hooks, block, ("pre-commit",))
    both = hook_path.read_text(encoding="utf-8")
    for marker in (MARKER_BEGIN, MARKER_END, PRIVACY_MARKER_BEGIN, PRIVACY_MARKER_END):
        assert both.count(marker) == 1

    uninstall(hooks, ("pre-commit",))
    assert PRIVACY_MARKER_BEGIN in hook_path.read_text(encoding="utf-8")
    assert MARKER_BEGIN not in hook_path.read_text(encoding="utf-8")
    uninstall(hooks, ("pre-commit",), **_PRIVACY)
    # The prune block appended after unterminated text leaves the newline it needed.
    assert hook_path.read_bytes() == original + b"\n"


def test_privacy_uninstall_restores_exact_bytes(hooks: Path) -> None:
    """The privacy block alone round-trips, including a missing final newline."""
    hook_path = hooks / "pre-commit"
    original = b"#!/bin/sh\r\necho keep"
    hook_path.write_bytes(original)

    install(hooks, render_privacy_block(sys.executable), ("pre-commit",), **_PRIVACY)
    uninstall(hooks, ("pre-commit",), **_PRIVACY)

    assert hook_path.read_bytes() == original


def test_main_installs_and_removes_the_privacy_block(tmp_path: Path) -> None:
    """main() wires the pre-commit block and leaves the prune events independent."""
    repo = tmp_path / "repo"
    _init_repo(repo)

    assert main(["--repo-root", str(repo)]) == 0
    assert main(["--repo-root", str(repo)]) == 0
    hooks_path = repo / ".git" / "hooks"
    pre_commit = (hooks_path / "pre-commit").read_text(encoding="utf-8")
    assert pre_commit.count(PRIVACY_MARKER_BEGIN) == 1
    assert MARKER_BEGIN not in pre_commit
    for event in HOOK_EVENTS:
        assert PRIVACY_MARKER_BEGIN not in (hooks_path / event).read_text(encoding="utf-8")

    assert main(["--repo-root", str(repo), "--uninstall"]) == 0
    assert (hooks_path / "pre-commit").read_text(encoding="utf-8") == "#!/bin/sh\n"


def _hook_env(**extra: str) -> dict[str, str]:
    """Environment for a commit whose hook imports this checkout's ``parrot``."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "SDD_PRIVATE_TERMS"}
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(_PACKAGE_SRC), env.get("PYTHONPATH", "")]))
    env.update(extra)
    return env


def _stage(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    _git(["add", "-f", relative], root)


def _commit(root: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "commit", "-m", "change"], cwd=root, capture_output=True, text=True, env=_hook_env(**env)
    )


def _unstage(root: Path, relative: str) -> None:
    _git(["rm", "--cached", "-f", relative], root)
    (root / relative).unlink()


def _checkouts(tmp_path: Path, python: str = sys.executable) -> tuple[Path, Path]:
    """A primary and a linked checkout sharing one installed privacy hook."""
    repo = tmp_path / "repo"
    _init_repo(repo)
    linked = tmp_path / "linked"
    _git(["worktree", "add", "-b", "wt", str(linked)], repo)
    install(repo / ".git" / "hooks", render_privacy_block(python), ("pre-commit",), **_PRIVACY)
    return repo, linked


def test_missing_interpreter_blocks_protected_paths(tmp_path: Path) -> None:
    """A missing interpreter blocks protected destinations only."""
    for checkout in _checkouts(tmp_path, str(tmp_path / "gone dir" / "python")):
        _stage(checkout, "sdd/note.md", "plain\n")
        blocked = _commit(checkout)
        assert blocked.returncode != 0
        assert "parrot sdd hooks install" in blocked.stderr
        _unstage(checkout, "sdd/note.md")

        _stage(checkout, f"src/{checkout.name}.txt", "unrelated\n")
        skipped = _commit(checkout)
        assert skipped.returncode == 0, skipped.stderr


def test_commit_with_private_term_is_blocked(tmp_path: Path) -> None:
    """Both checkouts block a private term; warnings alone and unrelated changes pass."""
    for checkout in _checkouts(tmp_path):
        _stage(checkout, "sdd/specs/note.md", f"met with {_TERM} today\n")
        blocked = _commit(checkout, SDD_PRIVATE_TERMS=_TERM)
        assert blocked.returncode != 0
        assert "kind=private-term" in blocked.stderr
        assert _TERM not in blocked.stdout + blocked.stderr
        _unstage(checkout, "sdd/specs/note.md")

        _stage(checkout, f"sdd/ledger/{checkout.name}.jsonl", f"met with {_TERM} today\n")
        warned = _commit(checkout, SDD_PRIVATE_TERMS=_TERM)
        assert warned.returncode == 0, warned.stderr
        assert "WARN" in warned.stderr


def test_rename_into_protected_path_is_inspected(tmp_path: Path) -> None:
    """A rename whose only protected side is its destination still starts the check."""
    repo, _ = _checkouts(tmp_path)
    _git(["mv", "seed.txt", ".parrot-seed"], repo)
    (repo / "artifacts" / "private").mkdir(parents=True)
    _git(["mv", ".parrot-seed", "artifacts/private/seed.txt"], repo)

    blocked = _commit(repo)

    assert blocked.returncode != 0
    assert "kind=private-path" in blocked.stderr


def test_privacy_block_runs_before_an_early_exit(tmp_path: Path) -> None:
    """Existing content that exits early cannot skip the check; its own failure still counts."""
    repo = tmp_path / "repo"
    _init_repo(repo)
    hook_path = repo / ".git" / "hooks" / "pre-commit"
    hook_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    install(hook_path.parent, render_privacy_block(sys.executable), ("pre-commit",), **_PRIVACY)
    _stage(repo, ".parrot/private-terms.txt", "synthetic\n")
    assert _commit(repo).returncode != 0
    _unstage(repo, ".parrot/private-terms.txt")

    hook_path.write_text("#!/bin/sh\nfalse\n", encoding="utf-8")
    install(hook_path.parent, render_privacy_block(sys.executable), ("pre-commit",), **_PRIVACY)
    _stage(repo, "src/a.txt", "a\n")
    assert _commit(repo).returncode != 0


def test_git_and_inspection_failures_block(tmp_path: Path) -> None:
    """A failing prefilter or an incomplete inspection never lets the commit through."""
    repo, linked = _checkouts(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_git = bin_dir / "git"
    fake_git.write_text("#!/bin/sh\nexit 128\n", encoding="utf-8")
    fake_git.chmod(0o755)
    # Run the hook directly: ``git commit`` puts its own exec path ahead of PATH.
    broken = subprocess.run(
        [str(repo / ".git" / "hooks" / "pre-commit")],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_hook_env(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}"),
    )
    assert broken.returncode != 0
    assert "Git could not list staged files" in broken.stderr

    for checkout in (repo, linked):
        _stage(checkout, "sdd/note.md", "plain\n")
        incomplete = _commit(checkout, SDD_PRIVATE_TERMS="ab")
        assert incomplete.returncode != 0
        assert "invalid terms configuration" in incomplete.stderr


@pytest.mark.parametrize("relative", [".parrot/private-terms.txt", "artifacts/private/run/scratch.txt"])
def test_private_path_only_commit_is_blocked(tmp_path: Path, relative: str) -> None:
    """Force-stage one synthetic private file; hook and direct check agree without echoing it."""
    for checkout in _checkouts(tmp_path):
        _stage(checkout, relative, f"{_TERM}\n")
        hooked = _commit(checkout)
        direct = subprocess.run(
            [sys.executable, "-m", "parrot.sdd.scripts.check_sdd_privacy", "--staged"],
            cwd=checkout,
            capture_output=True,
            text=True,
            env=_hook_env(),
        )
        assert hooked.returncode != 0
        assert direct.returncode == 1
        for result in (hooked, direct):
            assert f"path={relative}" in result.stderr
            assert _TERM not in result.stdout + result.stderr
        _unstage(checkout, relative)
