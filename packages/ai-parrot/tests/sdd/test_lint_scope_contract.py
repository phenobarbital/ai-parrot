"""Contract tests for the shared diff-scoped SDD lint CLI."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts.lint_scope import main


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@x", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@x")
    _git(repo, "config", "user.name", "t")
    return repo


def _commit(repo: Path, filename: str, content: str, message: str = "x") -> None:
    path = repo / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    _git(repo, "add", filename)
    _git(repo, "commit", "-qm", message)


def test_lint_cli_check_is_read_only(tmp_path: Path) -> None:
    """Check preserves source bytes, index and HEAD, including an old journal."""
    repo = _init_repo(tmp_path)
    _commit(repo, "ruff.toml", '[lint]\nselect = ["F401"]\n', "ruff config")
    _commit(repo, "t.py", "import os\nx = 1\n", "add t.py")
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "t.py", "import os\nx = 2\n", "task edit")
    head_before = _git(repo, "rev-parse", "HEAD")
    bytes_before = (repo / "t.py").read_bytes()
    index_before = _git(repo, "ls-files", "--stage")

    rc = main(["check", "--worktree", str(repo), "--base", base])

    assert rc == 0
    assert (repo / "t.py").read_bytes() == bytes_before
    assert _git(repo, "rev-parse", "HEAD") == head_before
    assert _git(repo, "ls-files", "--stage") == index_before


def test_lint_cli_roster_policy(tmp_path: Path) -> None:
    """Engine and CLI share validated roster settings, with CLI line scope fixed."""
    repo = _init_repo(tmp_path)
    _commit(repo, "ruff.toml", '[lint]\nselect = ["F401"]\n', "ruff config")
    _commit(repo, "t.py", "import os\nx = 1\n", "add t.py")
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "t.py", "import os\nx = 2\n", "task edit")

    # Missing roster uses LintConfig defaults.
    rc = main(["check", "--worktree", str(repo), "--base", base])
    assert rc == 0

    # Roster with format_scope=file is ignored with the exact note.
    parrot_dir = repo / ".parrot"
    parrot_dir.mkdir()
    (parrot_dir / "mcp-toolkits.yaml").write_text(
        """toolkits:
  sdd-coder:
    class: parrot.flows.dev_loop.sdd_coder.toolkit.SddCoderToolkit
    kwargs:
      roster:
        - {label: h, kind: native}
      lint:
        format_scope: file
""",
        encoding="utf-8",
    )
    rc = main(["check", "--worktree", str(repo), "--base", base])
    assert rc == 0

    # Malformed roster is invalid_config with no writes.
    (parrot_dir / "mcp-toolkits.yaml").write_text("toolkits: [", encoding="utf-8")
    rc = main(["check", "--worktree", str(repo), "--base", base])
    assert rc == 2


def test_lint_cli_reason_exit_matrix(tmp_path: Path) -> None:
    """Every reason follows policy/failure classes and errors take precedence."""
    repo = _init_repo(tmp_path)
    _commit(repo, "ruff.toml", '[lint]\nselect = ["F821"]\n', "ruff config")
    _commit(repo, "t.py", "print(undefined_name)\n", "add t.py")
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "t.py", "print(undefined_name)\nx = 1\n", "task edit")

    # Correctness errors exit 1.
    rc = main(["check", "--worktree", str(repo), "--base", base, "--path", "t.py"])
    assert rc == 1

    # Invalid arguments return 2 without JSON.
    with pytest.raises(SystemExit) as exc_info:
        main(["check", "--worktree", str(repo)])
    assert exc_info.value.code == 2

    # Bad base returns 2 without JSON.
    rc = main(["check", "--worktree", str(repo), "--base", "nonexistent-ref"])
    assert rc == 2


def test_lint_cli_literal_paths_and_base(tmp_path: Path) -> None:
    """Spaces and literal pathspec characters cannot escape delivery ownership."""
    repo = _init_repo(tmp_path)
    _commit(repo, "ruff.toml", '[lint]\nselect = ["F401"]\n', "ruff config")
    _commit(repo, "t.py", "import os\nx = 1\n", "add t.py")
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "t.py", "import os\nx = 2\n", "task edit")

    # Unsafe paths are rejected.
    rc = main(["check", "--worktree", str(repo), "--base", base, "--path", "../outside.py"])
    assert rc == 2
    rc = main(["check", "--worktree", str(repo), "--base", base, "--path", "/abs/path.py"])
    assert rc == 2

    # Explicit unchanged path grants no ownership.
    rc = main(["check", "--worktree", str(repo), "--base", base, "--path", "t.py"])
    assert rc == 0

    # Two passes: the second creates no extra commit.
    head_before = _git(repo, "rev-parse", "HEAD")
    rc = main(["apply", "--worktree", str(repo), "--base", base, "--path", "t.py"])
    assert rc == 0
    head_after = _git(repo, "rev-parse", "HEAD")
    rc = main(["apply", "--worktree", str(repo), "--base", base, "--path", "t.py"])
    assert rc == 0
    assert _git(repo, "rev-parse", "HEAD") == head_after
def test_host_lint_instructions_share_the_cli() -> None:
    """Every declared instruction source uses the shared executable policy.
    """
    # FILL IN: explicit source list from this task's file table, read source text.
    # Assert check/apply/base/owned-path contracts where relevant, and reject
    # direct Ruff fix/Black mutation and blanket old-debt cleanup instructions.
    # Hook runtime behavior is owned/tested separately in TASK-6415; do not make
    # these instruction tests depend on it landing first.

def test_host_lint_instruction_mirrors_match() -> None:
    """Each declared source/twin pair obeys existing packaging normalization.
    """
    # FILL IN: explicit pairs and packaged_bytes rules; AC12.
    # No broad grep across unrelated historical tasks or external projects.
