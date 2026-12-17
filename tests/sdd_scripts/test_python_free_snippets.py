"""FEAT-1043 M4: the shipped /sdd-done, /sdd-start and /sdd-fix need no python3."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from parrot.sdd.scripts import hook_context, task_started


def test_hook_context_matches_heredoc_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The 11 keys and their types; a missing FEAT_ID → main returns 2."""
    # Set up the required environment variables
    env = {
        "FEAT_ID": "FEAT-001",
        "SPEC_PATH": "sdd/specs/demo.spec.md",
        "BRANCH": "feat-FEAT-001-demo",
        "BASE_BRANCH": "dev",
        "WORKTREE_PATH": "/tmp/worktree",
        "PR_URL": "https://github.com/example/repo/pull/1",
        "MERGE_SHA": "abc123",
        "TEST_REPORT_MD": "",
        "GATE_JSON": "",
        "HOOK_ABORT_REASON": "",
        "DRY_RUN": "",
    }
    monkeypatch.setattr(os, "environ", env)

    # Test build_context returns the 11 keys with correct types
    ctx = hook_context.build_context(env)
    assert set(ctx.keys()) == {
        "feat_id",
        "spec_path",
        "branch",
        "base_branch",
        "worktree",
        "pr_url",
        "merge_sha",
        "test_report_md",
        "e2e_gate",
        "abort_reason",
        "dry_run",
    }
    assert ctx["feat_id"] == "FEAT-001"
    assert ctx["spec_path"] == "sdd/specs/demo.spec.md"
    assert ctx["branch"] == "feat-FEAT-001-demo"
    assert ctx["base_branch"] == "dev"
    assert ctx["worktree"] == "/tmp/worktree"
    assert ctx["pr_url"] == "https://github.com/example/repo/pull/1"
    assert ctx["merge_sha"] == "abc123"
    assert ctx["test_report_md"] is None
    assert ctx["e2e_gate"] is None
    assert ctx["abort_reason"] is None
    assert ctx["dry_run"] is False

    # Test that empty strings become None for optional fields
    env2 = dict(env)
    env2["PR_URL"] = ""
    env2["MERGE_SHA"] = ""
    ctx2 = hook_context.build_context(env2)
    assert ctx2["pr_url"] is None
    assert ctx2["merge_sha"] is None

    # Test that DRY_RUN == "1" becomes True
    env3 = dict(env)
    env3["DRY_RUN"] = "1"
    ctx3 = hook_context.build_context(env3)
    assert ctx3["dry_run"] is True

    # Test that missing FEAT_ID raises KeyError
    env_missing = {k: v for k, v in env.items() if k != "FEAT_ID"}
    with pytest.raises(KeyError):
        hook_context.build_context(env_missing)

    # Test that main returns 2 on missing FEAT_ID
    monkeypatch.setattr(os, "environ", env_missing)
    out_path = tmp_path / "context.json"
    result = hook_context.main([str(out_path)])
    assert result == 2
    assert not out_path.exists()

    # Test that main writes the context to the output file
    monkeypatch.setattr(os, "environ", env)
    result = hook_context.main([str(out_path)])
    assert result == 0
    assert out_path.exists()
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written["feat_id"] == "FEAT-001"


def test_task_started_is_best_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One task.started event in a tmp shared root; an unwritable root → exit 0 and a ⚠️ line."""
    # Create a fake git repository with .parrot/ledger
    repo = tmp_path / "repo"
    repo.mkdir()
    git_dir = repo / ".git"
    git_dir.mkdir()

    # Change cwd to the repo
    monkeypatch.chdir(repo)

    # Run task_started - should succeed and create the event
    result = task_started.main(["TASK-001", "demo-feature"])
    assert result == 0

    # Verify the event was written
    events_file = repo / ".parrot" / "ledger" / "events.jsonl"
    assert events_file.exists()
    events = events_file.read_text(encoding="utf-8").strip().split("\n")
    assert len(events) == 1
    event = json.loads(events[0])
    assert event["kind"] == "task.started"
    assert event["subject"] == "task:TASK-001"
    assert event["actor"] == "agent:sdd-start"
    assert event["payload"]["feature"] == "demo-feature"

    # Test best-effort behavior with an unwritable root
    # Make the ledger directory read-only to trigger an exception
    ledger_dir = repo / ".parrot" / "ledger"
    os.chmod(ledger_dir, 0o000)
    try:
        result2 = task_started.main(["TASK-002", "another-feature"])
        assert result2 == 0  # Should still return 0
        captured = capsys.readouterr()
        assert "⚠️" in captured.err
        assert "task.started ledger emission skipped" in captured.err
    finally:
        # Restore permissions for cleanup
        os.chmod(ledger_dir, 0o755)


# test_shipped_snippets_need_no_python3 (AC7) is appended by the host together with the sdd-done /
# sdd-start text, after this task's merge — do not add it here.


_ASSETS = Path(__file__).resolve().parents[2] / "packages/ai-parrot/src/parrot/sdd/_assets"
_SNIPPET_COMMANDS = ("sdd-done", "sdd-start", "sdd-fix")


def test_shipped_snippets_need_no_python3() -> None:
    """No python3 in any packaged host twin of sdd-done, sdd-start or sdd-fix (AC7)."""
    twins = [
        p
        for p in _ASSETS.rglob("*.md")
        if p.stem in _SNIPPET_COMMANDS or (p.name == "SKILL.md" and p.parent.name in _SNIPPET_COMMANDS)
    ]
    assert len(twins) >= 9, sorted(str(p.relative_to(_ASSETS)) for p in twins)
    offenders = sorted(str(p.relative_to(_ASSETS)) for p in twins if "python3" in p.read_text(encoding="utf-8"))
    assert not offenders, offenders
