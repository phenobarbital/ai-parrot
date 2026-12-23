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


def test_lint_cli_discovers_changed_python_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Without --path, as the hook and /sdd-done call it, every changed Python file is linted and no other."""
    repo = _init_repo(tmp_path)
    _commit(repo, "ruff.toml", '[lint]\nselect = ["E713"]\n', "ruff config")
    _commit(repo, "old.py", "y = not 1 in (1, 2)\n", "pre-existing debt")
    base = _git(repo, "rev-parse", "HEAD")
    changed = ["root.py", "pkg/sub/nested.py", "pkg/odd[1].py"]
    for name in changed:
        _commit(repo, name, "x = not 1 in (1, 2)\n", f"add {name}")
    _commit(repo, "notes.md", "not 1 in prose\n", "add notes")

    assert main(["check", "--worktree", str(repo), "--base", base]) == 0
    residual = json.loads(capsys.readouterr().out)["residual"]
    assert sorted(entry.rsplit(":", 2)[0] for entry in residual) == sorted(changed)

    assert main(["apply", "--worktree", str(repo), "--base", base]) == 0
    report = json.loads(capsys.readouterr().out)
    assert sorted(report["fixed_files"]) == sorted(changed)
    assert report["commit"] and _git(repo, "rev-parse", "HEAD").startswith(report["commit"])
    for name in changed:
        assert (repo / name).read_text(encoding="utf-8") == "x = 1 not in (1, 2)\n"
    assert (repo / "old.py").read_text(encoding="utf-8") == "y = not 1 in (1, 2)\n"


_REPO = Path(__file__).resolve().parents[4]
_ASSETS = _REPO / "packages/ai-parrot/src/parrot/sdd/_assets"
# (source, packaged twin) pairs this feature edits and regenerates.
_HOST_PAIRS = [
    (".claude/agents/sdd-worker.md", "claude/agents/sdd-worker.md"),
    (".agents/agents/sdd-worker/agent.md", "agents/agents/sdd-worker/agent.md"),
    (".codex/agents/sdd-worker.toml", "codex/agents/sdd-worker.toml"),
    (".claude/agents/sdd-coder.md", "claude/agents/sdd-coder.md"),
    (".claude/commands/sdd-done.md", "claude/commands/sdd-done.md"),
    (".claude/commands/sdd-fix.md", "claude/commands/sdd-fix.md"),
    (".agent/workflows/sdd-done.md", "agent/workflows/sdd-done.md"),
    (".agent/workflows/sdd-fix.md", "agent/workflows/sdd-fix.md"),
    (".agents/skills/sdd-done/SKILL.md", "agents/skills/sdd-done/SKILL.md"),
    (".agents/skills/sdd-fix/SKILL.md", "agents/skills/sdd-fix/SKILL.md"),
]
_DIRECT_MUTATION = ("ruff check --fix", "black -q", "black <", 'full lint pass"')


@pytest.mark.parametrize("source,_twin", _HOST_PAIRS)
def test_host_lint_instructions_share_the_cli(source: str, _twin: str) -> None:
    """Every declared instruction source uses the shared executable policy."""
    text = (_REPO / source).read_text(encoding="utf-8")
    if "sdd-coder" in source:
        # A coder never lints: the engine owns the pass at the merge boundary.
        assert "the engine owns lint writes" in text
        assert "parrot sdd lint apply" not in text
    else:
        assert "parrot sdd lint apply" in text
    if "sdd-worker" in source:
        assert "--base <task-base-sha> --path <each-task-owned-python-path>" in text
        assert "skipped" in text and "residual" in text and "tool_error" in text
        assert text.index("git rev-parse HEAD`") < text.index("parrot sdd lint apply")
    if "sdd-done" in source:
        assert "parrot sdd lint check" in text
        assert "origin/<base_branch>" in text
        assert "skipped" in text and "tool_error" in text
    for forbidden in _DIRECT_MUTATION:
        assert forbidden not in text, f"{source} still carries direct mutation: {forbidden}"
    assert "that is deliberate code improvement" not in text


@pytest.mark.parametrize("source,twin", _HOST_PAIRS)
def test_host_lint_instruction_mirrors_match(source: str, twin: str) -> None:
    """Each source/twin pair is identical after the existing packaging normalization."""
    from scripts.sdd.check_asset_sync import packaged_bytes

    src = (_REPO / source).read_bytes()
    assert packaged_bytes(src) == (_ASSETS / twin).read_bytes()


@pytest.mark.parametrize("value", ["nan", "inf", "-1", "0", "abc"])
def test_lint_cli_rejects_non_finite_or_non_positive_deadline(tmp_path: Path, value: str) -> None:
    """--deadline-s must be a finite, positive number."""
    with pytest.raises(SystemExit) as exc_info:
        main(["check", "--worktree", str(tmp_path), "--base", "HEAD", f"--deadline-s={value}"])
    assert exc_info.value.code == 2


def test_lint_cli_skip_reason_ignores_detail_text() -> None:
    """Only the reason code decides the class, never words inside the detail."""
    from parrot.sdd.scripts.lint_scope import _skip_reason

    assert _skip_reason("a.py: out_of_scope saw tool_failed text") == "out_of_scope"
    assert _skip_reason(".: tool_failed boom") == "tool_failed"
    assert _skip_reason("garbage") == ""


def test_lint_cli_rejects_literal_placeholder_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """FEAT-1085 AC 14: an explicit `<NNN>` --path exits 2 before the lint pass runs."""
    from parrot.flows.dev_loop.sdd_coder import lint

    repo = _init_repo(tmp_path)
    _commit(repo, "t.py", "x = 1\n")
    calls: list[tuple[object, ...]] = []

    async def _spy(*args: object, **kwargs: object) -> None:
        calls.append(args)

    monkeypatch.setattr(lint, "run_lint_pass", _spy)

    rc = main(["check", "--worktree", str(repo), "--base", "HEAD", "--path", "migrations/<NNN>_init.py"])

    assert rc == 2
    assert "literal <NNN> placeholder path not allowed: migrations/<NNN>_init.py" in capsys.readouterr().err
    assert calls == []
