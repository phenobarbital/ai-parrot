"""sdd-worker post-run format hook: black is opt-in via the repository's [tool.black].

Runs the shipped asset for real (bash + git + jq) in a throwaway repository on a
feature branch, with a fake ``black`` first on PATH that rewrites every file it is
given. Without ``[tool.black]`` in the root pyproject the hook must not touch the
files nor commit; with it, the existing behaviour (one style commit) is kept.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

HOOK = (
    Path(__file__).resolve().parents[2]
    / "src/parrot/sdd/_assets/claude/hooks/sdd-worker-format.sh"
)

pytestmark = pytest.mark.skipif(
    not (shutil.which("bash") and shutil.which("git") and shutil.which("jq")),
    reason="needs bash, git and jq",
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def _repo(tmp_path: Path, pyproject: str) -> tuple[Path, dict[str, str]]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "dev")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "pyproject.toml").write_text(pyproject)
    (repo / "mod.py").write_text("x = 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "feat-x")
    (repo / "mod.py").write_text("x = 2\n")
    _git(repo, "commit", "-q", "-am", "worker change")

    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "black"
    fake.write_text(
        '#!/usr/bin/env bash\nfor f in "$@"; do [[ "$f" == -* ]] && continue; '
        'echo "# reformatted" >> "$f"; done\n'
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    env = {
        **os.environ,
        "PATH": f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "PARROT_SKIP_SDD_FORMAT": "",
    }
    return repo, env


def _run(repo: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    payload = json.dumps({"agent_type": "sdd-worker", "cwd": str(repo)})
    return subprocess.run(
        ["bash", str(HOOK)], input=payload, env=env, capture_output=True, text=True, timeout=120
    )


def test_black_skipped_when_repository_does_not_configure_it(tmp_path: Path) -> None:
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n")
    head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, env)

    assert result.returncode == 0
    assert _git(repo, "rev-parse", "HEAD") == head, "no style commit may be created"
    assert (repo / "mod.py").read_text() == "x = 2\n", "files must be left untouched"
    assert "[tool.black]" in result.stdout


def test_black_runs_and_commits_when_repository_configures_it(tmp_path: Path) -> None:
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n\n[tool.black]\nline-length = 120\n")
    head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, env)

    assert result.returncode == 0
    assert _git(repo, "rev-parse", "HEAD") != head
    assert "style: apply black formatting" in _git(repo, "log", "-1", "--format=%s")
    assert (repo / "mod.py").read_text().endswith("# reformatted\n")
