"""Git integration checks for feature-scoped coder branch cleanup."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from uuid import UUID

import pytest
from click.testing import CliRunner

from parrot.sdd.cli import sdd
from parrot.sdd.scripts import prune_branches

FEATURE = "feat-FEAT-136-oauth2-clients-table"
EXECUTION = UUID("10a7a301-f84f-4b30-86c7-75d85b981a96")
ATTEMPT = f"{FEATURE}--TASK-324-a1-{EXECUTION.hex}"
REMOTE = f"refs/remotes/origin/{FEATURE}"


def git(repo: Path, *args: str) -> str:
    """Run Git in the temporary repository."""
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a delivered feature with dev still behind the task."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    git(tmp_path, "init", "-q", "-b", "dev")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.org")
    git(tmp_path, "commit", "-qm", "base", "--allow-empty")
    git(tmp_path, "switch", "-qc", FEATURE)
    git(tmp_path, "commit", "-qm", "task", "--allow-empty")
    git(tmp_path, "branch", ATTEMPT)
    path = tmp_path / "sdd/tasks/index/oauth2-clients-table.json"
    path.parent.mkdir(parents=True)
    index = {
        "feature": "oauth2-clients-table",
        "feature_id": "FEAT-136",
        "base_branch": "dev",
        "completed_at": "2026-12-26T19:53:54Z",
        "tasks": [
            {"id": "TASK-324", "status": "done", "verification": "verified"},
            {"id": "TASK-325", "status": "done", "verification": "forced"},
        ],
    }
    path.write_text(json.dumps(index), encoding="utf-8")
    git(tmp_path, "add", "sdd")
    git(tmp_path, "commit", "-qm", "close")
    git(tmp_path, "update-ref", REMOTE, "HEAD")
    git(tmp_path, "switch", "-q", "--detach")
    return tmp_path


def run(repo: Path, *args: str) -> int:
    """Target the test feature, independent of the caller's current checkout."""
    return prune_branches.main(["FEAT-136", "--root", str(repo), *args])


def heads(repo: Path) -> set[str]:
    """List local branches without checkout markers."""
    return set(git(repo, "for-each-ref", "--format=%(refname:strip=2)", "refs/heads").splitlines())


def test_preview_apply_and_repeat(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A pushed PR is sufficient. Ignore unrelated branches and preserve unverified and unique work."""
    legacy = f"{FEATURE}--TASK-324-a2"
    for name in (
        legacy,
        f"{FEATURE}--TASK-325-a1",
        f"{FEATURE}--TASK-999-a1",
        f"{FEATURE}--TASK-324-a1-manual",
        ATTEMPT.replace("136", "1360"),
        ATTEMPT.replace("-table", "-table-extra"),
    ):
        git(repo, "branch", name)
    git(repo, "commit", "-qm", "local only", "--allow-empty")
    git(repo, "branch", f"{FEATURE}--TASK-324-a3")
    before = heads(repo)
    for flags in ([], ["--dry-run"]):
        result = CliRunner().invoke(sdd, ["closeout", "prune-branches", "FEAT-136", "--root", str(repo), *flags])
        assert result.exit_code == 0, result.output
        assert "would delete 2, kept 3" in result.output
        assert heads(repo) == before
    assert run(repo, "--apply") == 0
    assert heads(repo) == before - {ATTEMPT, legacy}
    assert git(repo, "rev-parse", REMOTE) == git(repo, "rev-parse", FEATURE)
    assert run(repo, "--apply") == 0
    assert "deleted 0, kept 3" in capsys.readouterr().out


def test_base_fallback_requires_delivery(repo: Path) -> None:
    """An unpushed local commit or an old base with no index cannot prove delivery."""
    git(repo, "update-ref", "-d", REMOTE)
    git(repo, "update-ref", "refs/remotes/origin/dev", ATTEMPT)
    assert run(repo, "--apply") == 0
    assert ATTEMPT in heads(repo)
    git(repo, "update-ref", "refs/remotes/origin/dev", FEATURE)
    assert run(repo, "--apply") == 0
    assert ATTEMPT not in heads(repo)


def test_live_worktrees_and_execution_journals(repo: Path) -> None:
    """Preserve occupied attempts and refuse missing, corrupt, active or unsettled execution evidence."""
    checkout = repo / "feature tree"
    git(repo, "worktree", "add", "-q", str(checkout), FEATURE)
    occupied = ATTEMPT.replace("-a1-", "-a2-")
    git(repo, "worktree", "add", "-q", "-b", occupied, str(repo / "occupied"))
    journal = checkout / f".sdd-coder/executions/{EXECUTION}.json"
    journal.parent.mkdir(parents=True)
    record = {
        "execution_id": str(EXECUTION),
        "feature_id": "FEAT-136",
        "worktree_path": str(checkout),
        "status": "closed",
        "admitted_attempts": {},
        "native_reservations": {},
        "outstanding_job_ids": [],
    }
    for content in (
        None,
        "{",
        json.dumps(record | {"status": "active"}),
        json.dumps(record | {"outstanding_job_ids": ["job"]}),
    ):
        if content is not None:
            journal.write_text(content, encoding="utf-8")
        assert run(checkout, "--apply") == 0
        assert ATTEMPT in heads(repo)
    journal.write_text(json.dumps(record), encoding="utf-8")
    assert run(checkout, "--apply") == 0
    assert ATTEMPT not in heads(repo)
    assert occupied in heads(repo)


@pytest.mark.parametrize("moving_ref", [REMOTE, f"refs/heads/{ATTEMPT}"])
def test_moved_ref_aborts_whole_batch(repo: Path, monkeypatch: pytest.MonkeyPatch, moving_ref: str) -> None:
    """A concurrent change to either side must preserve every branch in the deletion batch."""
    git(repo, "branch", f"{FEATURE}--TASK-324-a2")
    before = heads(repo)
    original = prune_branches._git

    def change_before_update(root: Path, *args: str, commands: str | None = None) -> str:
        """Simulate a ref change after the final worktree check."""
        if commands is not None:
            git(repo, "update-ref", moving_ref, "dev")
        return original(root, *args, commands=commands)

    monkeypatch.setattr(prune_branches, "_git", change_before_update)
    assert run(repo, "--apply") == 2
    assert git(repo, "rev-parse", moving_ref) == git(repo, "rev-parse", "dev")
    assert heads(repo) == before


def test_detached_rebase_keeps_its_branch(repo: Path) -> None:
    """A branch temporarily detached by git rebase is still in use."""
    checkout = repo / "rebasing"
    git(repo, "worktree", "add", "-q", str(checkout), ATTEMPT)
    git(checkout, "switch", "-q", "--detach")
    state = Path(git(checkout, "rev-parse", "--absolute-git-dir")) / "rebase-merge"
    state.mkdir()
    (state / "head-name").write_text(f"refs/heads/{ATTEMPT}\n", encoding="utf-8")
    assert run(repo, "--apply") == 0
    assert ATTEMPT in heads(repo)


def test_closeout_hosts_only_apply_after_delivery() -> None:
    """All host assets must run the same helper while journals are still available."""
    assets = Path(prune_branches.__file__).parents[1] / "_assets"
    command = 'parrot sdd closeout prune-branches "$FEAT_ID" --root'
    for relative in ("claude/commands/sdd-done.md", "agent/workflows/sdd-done.md", "agents/skills/sdd-done/SKILL.md"):
        body = (assets / relative).read_text(encoding="utf-8")
        assert body.count(command) == 1
        before, after = body.split(command)
        assert "LEDGER_DELIVERY_PENDING" in before
        assert "--apply" in after.splitlines()[0]
        assert "git worktree remove" in after or "before removing it" in after
