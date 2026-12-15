"""Tests for the coder fallback gate (PreToolUse) and engine mark (PostToolUse) hooks."""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts import coder_fallback_gate as gate

ACTIVE = {"PARROT_SDD_CODER_PREFLIGHT": "reachable"}
BEGIN = "mcp__parrot-sdd-coder__coder_begin_execution"
PLAN = "mcp__parrot-sdd-coder__coder_plan"


@pytest.fixture
def git_worktree(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path.resolve()


def _text(obj: dict) -> list[dict]:
    return [{"type": "text", "text": json.dumps(obj)}]


def _edit(root: Path, rel: str, session: str = "s1", tool: str = "Edit") -> dict:
    return {"session_id": session, "cwd": str(root), "tool_name": tool, "tool_input": {"file_path": rel}}


def _bash(root: Path, command: str, session: str = "s1") -> dict:
    return {"session_id": session, "cwd": str(root), "tool_name": "Bash", "tool_input": {"command": command}}


def _denied(out: dict) -> bool:
    return out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


def test_inactive_never_denies(git_worktree: Path) -> None:
    p = _edit(git_worktree, str(git_worktree / "packages" / "x.py"))
    assert gate.gate_decision(p, environ={}) == {}
    assert gate.gate_decision(p, environ={"PARROT_SDD_CODER_PREFLIGHT": "unreachable:x"}) == {}


def test_edit_rules(git_worktree: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    assert _denied(gate.gate_decision(_edit(git_worktree, str(git_worktree / "packages" / "x.py")), environ=ACTIVE))
    assert _denied(gate.gate_decision(_edit(git_worktree, "packages/x.py", tool="Write"), environ=ACTIVE))
    nb = {
        "session_id": "s1",
        "cwd": str(git_worktree),
        "tool_name": "NotebookEdit",
        "tool_input": {"notebook_path": str(git_worktree / "a.ipynb")},
    }
    assert _denied(gate.gate_decision(nb, environ=ACTIVE))
    assert gate.gate_decision(_edit(git_worktree, str(git_worktree / "sdd/tasks/index/x.json")), environ=ACTIVE) == {}
    outside = tmp_path_factory.mktemp("outside") / "f.txt"
    assert gate.gate_decision(_edit(git_worktree, str(outside)), environ=ACTIVE) == {}


@pytest.mark.parametrize(
    "command",
    [
        "parrot sdd task close TASK-1 slug verified",
        "PYTHONPATH=a parrot sdd lint apply --path x",
        "cd w && bash scripts/sdd/close_task.sh TASK-1",
        "echo hi; parrot sdd task close X",
    ],
)
def test_bash_denied(git_worktree: Path, command: str) -> None:
    assert _denied(gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE))


@pytest.mark.parametrize("command", ["git status", "echo 'parrot sdd task close'", "parrot sdd lint check"])
def test_bash_allowed(git_worktree: Path, command: str) -> None:
    assert gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE) == {}


def test_unbalanced_quote_fails_closed(git_worktree: Path) -> None:
    out = gate.gate_decision(_bash(git_worktree, "echo 'oops"), environ=ACTIVE)
    assert _denied(out)
    assert "could not verify" in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_engine_mark_unlocks_only_same_session(git_worktree: Path) -> None:
    ok = _text({"status": "ok", "data": {"fallback_required": False}})
    gate.record_mark({"session_id": "s1", "cwd": str(git_worktree), "tool_name": BEGIN, "tool_response": ok})
    target = str(git_worktree / "packages" / "x.py")
    assert gate.gate_decision(_edit(git_worktree, target), environ=ACTIVE) == {}
    assert _denied(gate.gate_decision(_edit(git_worktree, target, session="s2"), environ=ACTIVE))


def test_engine_outcome() -> None:
    ok = _text({"status": "ok", "data": {"fallback_required": False}})
    assert gate.engine_outcome(BEGIN, ok) == ("engine", "")
    assert gate.engine_outcome(PLAN, {"content": ok}) == ("engine", "")
    assert gate.engine_outcome(BEGIN, json.dumps({"status": "ok", "data": {}})) == ("engine", "")
    fb = _text({"status": "ok", "data": {"fallback_required": True, "fallback_reason": "all_down"}})
    assert gate.engine_outcome(BEGIN, fb) == ("engine_fallback", "all_down")
    fb2 = _text({"status": "ok", "data": {"fallback_required": True}})
    assert gate.engine_outcome(BEGIN, fb2) == ("engine_fallback", "fallback_required")
    err = _text({"status": "error", "error": {"code": "roster_empty"}})
    assert gate.engine_outcome(PLAN, err) == ("engine_fallback", "roster_empty")
    assert gate.engine_outcome(PLAN, _text({"status": "error", "error": {"code": "other"}})) is None
    assert gate.engine_outcome(PLAN, "garbage") is None
    assert gate.engine_outcome("Bash", ok) is None


def test_mark_never_downgraded_and_fallback_replaces(git_worktree: Path) -> None:
    base = {"session_id": "s1", "cwd": str(git_worktree)}
    ok = _text({"status": "ok", "data": {}})
    path = gate.record_mark({**base, "tool_name": BEGIN, "tool_response": ok})
    assert gate.record_mark({**base, "tool_name": BEGIN, "tool_response": "garbage"}) is None
    assert json.loads(path.read_text())["state"] == "engine"
    fb = _text({"status": "ok", "data": {"fallback_required": True, "fallback_reason": "r"}})
    gate.record_mark({**base, "tool_name": BEGIN, "tool_response": fb})
    assert json.loads(path.read_text())["state"] == "engine_fallback"
    gate.record_mark({**base, "tool_name": PLAN, "tool_response": ok})
    assert json.loads(path.read_text())["state"] == "engine_fallback"


def test_mark_path_rejects_bad_session(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        gate.mark_path(tmp_path, "../evil")


def test_main_malformed_stdin_active_denies(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setenv("PARROT_SDD_CODER_PREFLIGHT", "reachable")
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    gate.main(["gate", "--hook"])
    assert _denied(json.loads(capsys.readouterr().out))


def test_main_malformed_stdin_inactive_allows(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.delenv("PARROT_SDD_CODER_PREFLIGHT", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    gate.main(["gate", "--hook"])
    assert json.loads(capsys.readouterr().out) == {}


def test_main_mark_never_raises(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    gate.main(["mark", "--hook"])
    assert json.loads(capsys.readouterr().out) == {}
