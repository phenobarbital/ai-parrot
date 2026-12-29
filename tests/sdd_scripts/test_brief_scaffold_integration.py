"""End-to-end brief scaffold in a real worktree — FEAT-698 / TASK-4438."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from parrot.sdd.scripts import close_task
from parrot.sdd.scripts.check_task_graph import check_graph
from scripts.sdd.brief_meta import BriefMeta, emit_brief_frontmatter, parse_brief, write_brief_index
from scripts.sdd.ensure_worktree import main

_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def tmp_git_repo(tmp_path: Path) -> Path:
    """A clone with an ``origin`` remote and a pushed ``dev`` branch."""
    origin_dir = tmp_path / "origin.git"
    work_dir = tmp_path / "work"

    subprocess.run(["git", "init", "--bare", str(origin_dir)], check=True)
    subprocess.run(["git", "init", str(work_dir)], check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=work_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=work_dir, check=True)

    (work_dir / "README.md").write_text("demo", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=work_dir, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=work_dir, check=True)
    subprocess.run(["git", "branch", "-M", "dev"], cwd=work_dir, check=True)
    subprocess.run(["git", "remote", "add", "origin", str(origin_dir)], cwd=work_dir, check=True)
    subprocess.run(["git", "push", "-u", "origin", "dev"], cwd=work_dir, check=True)
    return work_dir


def test_brief_scaffold_round_trip(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """ensure_worktree --brief-key → brief + task + index → check_task_graph clean."""
    monkeypatch.chdir(tmp_git_repo)

    rc = main(["--slug", "fix-null-deref", "--brief-key", "abc123", "--base-branch", "dev", "--json"])
    assert rc == 0
    plan = json.loads(capsys.readouterr().out)
    wt = Path(plan["path"])
    assert wt.is_dir()
    assert plan["name"] == "fix-abc123-fix-null-deref"

    # No upstream on the fresh worktree branch.
    upstream = subprocess.run(["git", "rev-parse", "--abbrev-ref", "@{u}"], cwd=wt, capture_output=True, text=True)
    assert upstream.returncode != 0

    meta = BriefMeta.model_validate(
        {
            "kind": "brief",
            "slug": "fix-null-deref",
            "key": "abc123",
            "base_branch": "dev",
            "source": {"type": "text", "ref": "null deref in foo"},
            "created": "2026-10-17",
        }
    )
    brief = wt / meta.brief_path
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(emit_brief_frontmatter(meta) + "\n# Brief\n", encoding="utf-8")
    assert parse_brief(brief) == meta

    task_rel = f"{meta.tasks_dir}/HOTFIX-abc123-1-fix.md"
    task_file = wt / task_rel
    task_file.parent.mkdir(parents=True, exist_ok=True)
    task_file.write_text("# HOTFIX-abc123-1\n", encoding="utf-8")
    index = write_brief_index(
        meta,
        [{"id": "HOTFIX-abc123-1", "slug": "fix", "title": "Fix null deref", "file": task_rel}],
        wt,
    )

    result = subprocess.run(
        [sys.executable, "-m", "scripts.sdd.check_task_graph", str(index)],
        cwd=_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _materialize_plan(repo: Path, capsys, monkeypatch) -> tuple[Path, Path, Path]:
    """Provision a brief worktree holding a filled plan and its one-task index."""
    monkeypatch.chdir(repo)
    assert main(["--slug", "demo-fix", "--brief-key", "abc123", "--base-branch", "dev", "--json"]) == 0
    wt = Path(json.loads(capsys.readouterr().out)["path"])

    text = (_ROOT / "sdd/templates/plan.md").read_text(encoding="utf-8")
    for placeholder, value in {
        "<slug>": "demo-fix",
        "<key>": "abc123",
        "<base_branch>": "dev",
        "<source_type>": "text",
        "<source_ref>": "demo",
        "<source_url>": "null",
        "<created>": '"2026-12-29"',
        "<path/to/file>": "README.md",
        "<path/to/test_file.py>": "tests/test_demo.py",
    }.items():
        text = text.replace(placeholder, value)
    plan = wt / "sdd/briefs/demo-fix.plan.md"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(text, encoding="utf-8")

    meta = parse_brief(plan)
    task = {"id": "HOTFIX-abc123-1", "slug": "demo-fix", "title": "Demo fix", "file": meta.brief_path}
    return wt, plan, write_brief_index(meta, [task], wt)


def test_plan_scaffold_round_trip(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """FEAT-1092 AC2: worktree → plan + one-task index → graph clean → closed in place."""
    wt, plan, index = _materialize_plan(tmp_git_repo, capsys, monkeypatch)
    header = json.loads(index.read_text(encoding="utf-8"))
    assert header["spec"] == header["tasks"][0]["file"] == "sdd/briefs/demo-fix.plan.md"

    report = check_graph(index, wt)
    assert report.errors == [], report.errors

    monkeypatch.chdir(wt)
    monkeypatch.setattr(close_task, "_emit_task_closed", lambda *_args: None)
    assert close_task.main(["HOTFIX-abc123-1", "demo-fix", "verified"]) == 0
    assert "**Status**: done" in plan.read_text(encoding="utf-8").splitlines()
    assert json.loads(index.read_text(encoding="utf-8"))["tasks"][0]["status"] == "done"


def test_plan_inline_run_commits_the_documented_paths(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """FEAT-1092 AC9: the paths the procedure stages for an inline run commit, and the close commits after them."""
    wt, _plan, index = _materialize_plan(tmp_git_repo, capsys, monkeypatch)
    procedure = (_ROOT / ".claude/commands/sdd-brief.md").read_text(encoding="utf-8")
    always = procedure[procedure.index("Step 11 stages ") :].split(" plus", 1)[0]
    paths = [path.replace("<slug>", "demo-fix") for path in re.findall(r"`(sdd/[^`]+)`", always)]
    assert paths == ["sdd/briefs/demo-fix.plan.md", "sdd/briefs/demo-fix.index.json"]

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=wt, check=True, capture_output=True, text=True).stdout

    git("add", "--", *paths)
    git("commit", "-m", "sdd: add plan")

    monkeypatch.chdir(wt)
    monkeypatch.setattr(close_task, "_emit_task_closed", lambda *_args: None)
    assert close_task.main(["HOTFIX-abc123-1", "demo-fix", "verified"]) == 0
    assert sorted(git("diff", "--cached", "--name-only").split()) == sorted(paths)
    git("commit", "-m", "sdd: complete HOTFIX-abc123-1")
    assert git("status", "--porcelain", "--untracked-files=no") == ""
