"""Tests for the coder fallback gate (PreToolUse) and engine mark (PostToolUse) hooks."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts import coder_fallback_gate as gate
from parrot.sdd.scripts import native_claude_sandbox

ACTIVE = {"PARROT_SDD_CODER_PREFLIGHT": "reachable"}
BEGIN = "mcp__parrot-sdd-coder__coder_begin_execution"
PLAN = "mcp__parrot-sdd-coder__coder_plan"

DENIED_BASH = [
    "bash -c 'parrot sdd task close X'",
    "sh -c 'echo x > packages/a.py'",
    'eval "parrot sdd task close X"',
    "P=parrot; $P sdd task close X",
    "$P sdd task close X",
    "parrot --quiet sdd task close X",
    "python -m parrot.sdd.cli task close X",
    'python3 -c \'open("packages/a.py", "w")\'',
    "echo x > packages/a.py",
    "printf x >> packages/a.py",
    "sed -i s/a/b/ packages/a.py",
    "tee packages/a.py",
    "cp /tmp/x packages/a.py",
    "git apply /tmp/p.diff",
    "git checkout -- packages/a.py",
    "git -c core.pager=cat log",
    "git log --output=packages/a.py",
    "git log --out=packages/a.py",
    'echo \'{"state":"engine"}\' > .sdd-coder/fallback-gate/s1.json',
    "echo x > sdd/../packages/a.py",
    "cd packages && echo x > a.py",
    "echo x > $HOME/a",
    "ls\ncat x",
    "echo `date`",
    "echo $(date)",
    "cat <<EOF",
    "sleep 1 & ls",
    "( ls )",
    "/usr/bin/cat x",
    "sleep 15 # wait",
    "env ls",
    "find . -delete",
    "sort -o packages/a.py x",
    "rg --pre cat x",
    "echo 'parrot sdd task close'",
    "X=1",
    "> packages/a.py",
    "echo x >packages/a.py",
    "echo x 1>packages/a.py",
    "git grep -Ocat x",
    "find . ';' true -fprint packages/a.py",
    "echo $'\\'' > packages/a.py # '",
    "find . ${Z:--fprint} packages/a.py",
    "find . -{fprint,packages/a.py}",
    "find . '|' true -delete",
    "find . \\; true -delete",
    'echo "$HOME"',
    "sort --compress-program=sh sdd/x",
    "rg --hostname-bin=sh x",
    "ripgrep x",
    "date -s 2020-01-01",
    "date --set=2020-01-01",
    # issue:2e87824c98f9: the six reproduced bypasses (C1-C6) and their neighbours.
    "printf -v x 'a[\\x24(echo pwned >packages/a.py)]'; test -v 'b[x]'",
    "printf -vx 'a[\\x24(touch packages/a.py)]'",
    "printf -v HOME %s sdd; git status",
    "test -v 'b[x]'",
    "[ -v 'b[x]' ]",
    "[ ! -R x ]",
    "git grep --no-index -lO'cp packages/a.py packages/b.py;true' orig -- packages/a.py",
    "git grep -n x",
    "git log -pOcat",
    "find ../packages -delet?",
    "find . -name x",
    "rg --pr* x run.sh",
    "rg -n x",
    "ls sdd/*",
    "cat sdd/?",
    "jq .tasks[] sdd/x.json",
    "git -C sdd/r status",
    "cd sdd/r && git status",
    "cd sdd && python3 -c 'import uuid; print(uuid.uuid4())'",
    "cd . && parrot sdd lint check",
    # TASK-6695 review: parrot flags (preflight --worktree starts that checkout's MCP server), Unicode descriptor
    # numbers, tilde expansion, diff --paginate, sort temp files, git --help / --ext-diff / --textconv.
    "parrot sdd coder preflight --worktree /tmp/elsewhere --json",
    "parrot sdd coder preflight --work=/tmp/elsewhere",
    "parrot sdd coder preflight --json=1",
    "parrot sdd lint check --worktree /tmp/elsewhere --base HEAD",
    "parrot sdd lint check --base --worktree=/tmp/x",
    "parrot sdd lint check -h",
    "parrot sdd worktree root --root /tmp/main extra",
    "echo x >& ²",
    "echo x >&²",
    "git -C ~+/.. status",
    "cat ~/x",
    "echo a=~/x",
    "diff -l a b",
    "diff -ul a b",
    "diff --paginate a b",
    "diff --pag a b",
    "sort -T /tmp sdd/x",
    "sort --temporary-directory=/tmp sdd/x",
    "sort --buffer-size=1 --temp=/tmp sdd/x",
    "git --no-pager log --help",
    "git log --hel",
    "git diff --ext-diff --no-index /dev/null sdd/input",
    "git log -p --textconv",
]
ALLOWED_BASH = [
    "git status",
    "parrot sdd lint check",
    "printenv PARROT_SDD_CODER_PREFLIGHT",
    "sleep 15",
    "python3 -c 'import uuid; print(uuid.uuid4())'",
    "cat /proc/sys/kernel/random/uuid",
    "git -C {root} log --oneline -5",
    "git rev-parse --show-toplevel && git branch --show-current",
    "ls -la sdd/tasks",
    "grep -n x packages/a.py",
    "grep -n 'x$' packages/a.py",
    "echo 'a|b' | head -1",
    "jq .tasks sdd/tasks/index/x.json > /dev/null 2>&1",
    "jq . sdd/tasks/index/x.json > sdd/tasks/index/x.json.tmp",
    "cat x | head -5",
    "parrot sdd coder preflight --json",
    "[ -f x ] && echo yes",
    "git diff --stat origin/dev...HEAD",
    "git log --oneline -3 origin/dev",
    "sleep 15 && printenv PARROT_SDD_CODER_PREFLIGHT",
    "echo ''",
    "date -u +%Y-%m-%dT%H:%M:%S+00:00",
    "date -Iseconds",
    "grep -n '[a-z]*' packages/a.py",
    "echo '*' \\? \\[",
    "[ -d sdd ] && echo yes",
    "printf '%s\\n' -v",
    "printf -- -v",
    "git log --oneline HEAD~3",
    "cd sdd",
    "parrot sdd coder preflight --json --timeout 5",
    "parrot sdd coder preflight --worktree {root} --json",
    "parrot sdd lint check --worktree {root} --base origin/dev --path packages/a.py",
    "parrot sdd worktree root --root /tmp/main",
    "echo x >&2",
    "echo '~' 'a=~/x'",
    "diff -u a b",
    "sort -k2 sdd/x",
    "git diff --no-ext-diff",
]


@pytest.fixture(autouse=True)
def _no_launcher_roots(monkeypatch: pytest.MonkeyPatch) -> None:
    """Worker sessions export both variables; without this, record_mark would write into the real worktree."""
    monkeypatch.delenv(gate.ROOTS_ENV, raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


def _frozen(root: Path) -> dict[str, str]:
    """ACTIVE plus the launcher's frozen roots naming root."""
    return {**ACTIVE, gate.ROOTS_ENV: os.pathsep.join((str(root), str(root / ".git"), str(root)))}


def _mark(session: str = "s1", tool: str = BEGIN, state: str = "engine") -> dict:
    """A mark as record_mark writes it."""
    return {
        "schema": 1,
        "session_id": session,
        "state": state,
        "reason": "",
        "tool": tool,
        "preflight": "reachable",
        "recorded_at": "2026-12-20T00:00:00+00:00",
    }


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


def test_worker_startup_metadata_commands_pass_active_gate(git_worktree: Path) -> None:
    """Check the startup recipes shipped to workers before the engine responds."""
    root = Path(__file__).resolve().parents[4]
    prompt = (root / ".claude/agents/sdd-worker.md").read_text()
    packaged = root / "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md"
    assert packaged.read_text() == prompt

    startup = prompt.split("## Startup Sequence", 1)[1].split("### 2.", 1)[0]
    # The indented Bash block in the closure bullet is executed after implementation.
    metadata = re.sub(r"(?ms)^- Closure:[^\n]*\n\s*```bash\n.*?^  ```$", "", startup)
    commands = re.findall(r"(?ms)^ *```bash\n(.*?)^ *```", metadata)
    assert commands, "Expected the linked-worktree check in the startup instructions"
    for command in commands:
        assert gate.gate_decision(_bash(git_worktree, command.strip()), environ=_frozen(git_worktree)) == {}
    # An inline recipe (e.g. the old review profile assignment) is executable too.
    assert "$(" not in metadata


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


@pytest.mark.parametrize("command", ALLOWED_BASH)
def test_bash_allowed(git_worktree: Path, command: str) -> None:
    command = command.format(root=git_worktree)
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


def test_roots_env_matches_native_sandbox() -> None:
    assert gate.ROOTS_ENV == native_claude_sandbox.ROOTS_ENV


def test_frozen_root_wins_over_cwd(git_worktree: Path) -> None:
    nested = git_worktree / "sdd" / "nested"
    nested.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(nested)], check=True)
    target = str(git_worktree / "packages" / "x.py")
    payload = {"session_id": "s1", "cwd": str(nested), "tool_name": "Edit", "tool_input": {"file_path": target}}
    # Without the frozen roots, the nested repo's root is used and the edit is allowed (hazard)
    assert gate.gate_decision(payload, environ=ACTIVE) == {}
    # With the frozen roots, the worktree root is used and the edit is denied
    assert _denied(gate.gate_decision(payload, environ=_frozen(git_worktree)))
    # record_mark with the frozen root writes the mark there and the same edit is then allowed
    mark_path = gate.record_mark(
        {
            "session_id": "s1",
            "cwd": str(nested),
            "tool_name": BEGIN,
            "tool_response": _text({"status": "ok", "data": {"fallback_required": False}}),
        },
        environ=_frozen(git_worktree),
    )
    assert mark_path == gate.mark_path(git_worktree, "s1")
    assert gate.gate_decision(payload, environ=_frozen(git_worktree)) == {}


def test_claude_project_dir_fallback(git_worktree: Path) -> None:
    # With CLAUDE_PROJECT_DIR set, it should be used as the root
    payload = {
        "session_id": "s1",
        "cwd": str(git_worktree / "sdd" / "nested"),
        "tool_name": "Edit",
        "tool_input": {"file_path": str(git_worktree / "packages" / "x.py")},
    }
    assert gate.project_root(payload, {**ACTIVE, "CLAUDE_PROJECT_DIR": str(git_worktree)}) == git_worktree
    # A malformed ROOTS_ENV (two parts) should fall through to worktree_root
    assert (
        gate.project_root(payload, {**ACTIVE, gate.ROOTS_ENV: os.pathsep.join(("a", "b"))})
        == git_worktree / "sdd" / "nested"
    )
    # An empty part in ROOTS_ENV should also fall through to worktree_root
    assert (
        gate.project_root(payload, {**ACTIVE, gate.ROOTS_ENV: os.pathsep.join(("", "a", "b"))})
        == git_worktree / "sdd" / "nested"
    )


def test_forged_mark_is_ignored(git_worktree: Path) -> None:
    # A hand-written {"state": "engine"} does not lift the gate
    forged = {"state": "engine"}
    forged_path = gate.mark_path(git_worktree, "s1")
    forged_path.parent.mkdir(parents=True, exist_ok=True)
    forged_path.write_text(json.dumps(forged))
    assert _denied(
        gate.gate_decision(
            {
                "session_id": "s1",
                "cwd": str(git_worktree),
                "tool_name": "Edit",
                "tool_input": {"file_path": str(git_worktree / "packages" / "x.py")},
            },
            environ=ACTIVE,
        )
    )
    # A complete mark carrying another session_id, or a non-engine tool, at this session's path does not lift it either
    for forged in (_mark(session="s2"), _mark(tool="Bash")):
        forged_path.write_text(json.dumps(forged))
        assert _denied(gate.gate_decision(_edit(git_worktree, "packages/x.py"), environ=ACTIVE))
    # The same mark with this session and an engine tool does lift it, so the denials above come from validation
    forged_path.write_text(json.dumps(_mark()))
    assert gate.gate_decision(_edit(git_worktree, "packages/x.py"), environ=ACTIVE) == {}


def test_symlinked_mark_is_ignored(git_worktree: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    # (a) A valid _mark() written outside the worktree and os.symlink'ed to the mark path is ignored
    outside = tmp_path_factory.mktemp("outside") / "mark.json"
    outside.write_text(json.dumps(_mark()))
    mark_path = gate.mark_path(git_worktree, "s1")
    mark_path.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(str(outside), mark_path)
    assert _denied(
        gate.gate_decision(
            {
                "session_id": "s1",
                "cwd": str(git_worktree),
                "tool_name": "Edit",
                "tool_input": {"file_path": str(git_worktree / "packages" / "x.py")},
            },
            environ=ACTIVE,
        )
    )
    # (b) A fresh worktree whose root/.sdd-coder/fallback-gate is a symlink to root/sdd/m holding a valid s1.json is ignored
    # First, remove the existing .sdd-coder directory
    sdd_coder = git_worktree / ".sdd-coder"
    if sdd_coder.exists():
        shutil.rmtree(sdd_coder)
    sdd_m = git_worktree / "sdd" / "m"
    sdd_m.mkdir(parents=True, exist_ok=True)
    sdd_m_json = sdd_m / "s1.json"
    sdd_m_json.write_text(json.dumps(_mark()))
    sdd_coder.symlink_to(sdd_m)
    assert _denied(
        gate.gate_decision(
            {
                "session_id": "s1",
                "cwd": str(git_worktree),
                "tool_name": "Edit",
                "tool_input": {"file_path": str(git_worktree / "packages" / "x.py")},
            },
            environ=ACTIVE,
        )
    )
    # record_mark should raise ValueError for the symlinked directory case
    with pytest.raises(ValueError, match="symlinked mark directory"):
        gate.record_mark(
            {
                "session_id": "s1",
                "cwd": str(git_worktree),
                "tool_name": BEGIN,
                "tool_response": _text({"status": "ok", "data": {"fallback_required": False}}),
            },
            environ=ACTIVE,
        )


def test_record_mark_replaces_a_forged_mark(git_worktree: Path) -> None:
    # First, write a forged mark
    forged = {"state": "engine"}
    forged_path = gate.mark_path(git_worktree, "s1")
    forged_path.parent.mkdir(parents=True, exist_ok=True)
    forged_path.write_text(json.dumps(forged))
    # record_mark with a real BEGIN ok response should replace it
    gate.record_mark(
        {
            "session_id": "s1",
            "cwd": str(git_worktree),
            "tool_name": BEGIN,
            "tool_response": _text({"status": "ok", "data": {"fallback_required": False}}),
        },
        environ=ACTIVE,
    )
    # Now the file satisfies _valid_mark and the Edit is allowed
    assert (
        gate.gate_decision(
            {
                "session_id": "s1",
                "cwd": str(git_worktree),
                "tool_name": "Edit",
                "tool_input": {"file_path": str(git_worktree / "packages" / "x.py")},
            },
            environ=ACTIVE,
        )
        == {}
    )


@pytest.mark.parametrize("command", DENIED_BASH)
def test_pre_engine_bash_denied(git_worktree: Path, command: str) -> None:
    assert _denied(gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE))


def test_bash_denied_through_sdd_symlink(git_worktree: Path) -> None:
    (git_worktree / "sdd").mkdir()
    (git_worktree / "packages").mkdir()
    os.symlink("../packages", git_worktree / "sdd" / "link")
    assert _denied(gate.gate_decision(_bash(git_worktree, "echo x > sdd/link/a.py"), environ=ACTIVE))
    assert gate.gate_decision(_bash(git_worktree, "echo x > sdd/a.txt"), environ=ACTIVE) == {}


def test_bash_deny_reason(git_worktree: Path) -> None:
    out = gate.gate_decision(_bash(git_worktree, "sed -i s/a/b/ packages/a.py"), environ=ACTIVE)
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.startswith("coder fallback gate:")
    assert "sed" in reason
    assert gate.ALLOWED_SUMMARY in reason
    assert gate.REASON in reason


def test_bash_violation_raises_on_unbalanced_quote(git_worktree: Path) -> None:
    with pytest.raises(ValueError):
        gate.bash_violation("echo 'oops", root=git_worktree, cwd=git_worktree)


@pytest.mark.parametrize("command", DENIED_BASH)
def test_pre_engine_rules_off_when_inactive_or_unlocked(git_worktree: Path, command: str) -> None:
    assert gate.gate_decision(_bash(git_worktree, command), environ={}) == {}
    # Write a valid mark to unlock the gate
    mark_path = gate.mark_path(git_worktree, "s1")
    mark_path.parent.mkdir(parents=True, exist_ok=True)
    mark_path.write_text(json.dumps(_mark()))
    assert gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE) == {}


def test_tools_run_only_from_the_root(git_worktree: Path) -> None:
    """git, parrot and python start only in the worktree root (issue:2e87824c98f9 C2, C4).

    A cwd under sdd/ could hold a nested repository with a core.fsmonitor or a planted uuid.py; git -C back to the
    root stays allowed.
    """
    sdd = git_worktree / "sdd"
    sdd.mkdir()
    for command in ("git status", "python3 -c 'import uuid; print(uuid.uuid4())'", "parrot sdd lint check"):
        moved = {**_bash(git_worktree, command), "cwd": str(sdd)}
        assert _denied(gate.gate_decision(moved, environ=ACTIVE)), command
        assert gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE) == {}, command
    back = {**_bash(git_worktree, f"git -C {git_worktree} status"), "cwd": str(sdd)}
    assert gate.gate_decision(back, environ=ACTIVE) == {}


def test_glob_deny_reason(git_worktree: Path) -> None:
    out = gate.gate_decision(_bash(git_worktree, "rg --pr* x run.sh"), environ=ACTIVE)
    assert "unquoted glob" in out["hookSpecificOutput"]["permissionDecisionReason"]


def _tool(root: Path, tool: str, tool_input: dict, session: str = "s1") -> dict:
    return {"session_id": session, "cwd": str(root), "tool_name": tool, "tool_input": tool_input}


def test_monitor_command_judged_like_bash(git_worktree: Path) -> None:
    """issue:0ec48d1391e6: Monitor runs a shell command, so the Bash allowlist judges it."""
    base = {"description": "x", "timeout_ms": 1000}
    bad = _tool(git_worktree, "Monitor", {**base, "command": "echo x > packages/a.py"})
    out = gate.gate_decision(bad, environ=ACTIVE)
    assert _denied(out)
    assert out["hookSpecificOutput"]["permissionDecisionReason"].startswith("coder fallback gate:")
    assert gate.gate_decision(_tool(git_worktree, "Monitor", {**base, "command": "sleep 15"}), environ=ACTIVE) == {}
    ws = _tool(git_worktree, "Monitor", {**base, "ws": {"url": "ws://localhost:1"}})
    assert gate.gate_decision(ws, environ=ACTIVE) == {}
    assert gate.gate_decision(bad, environ={}) == {}


def test_agent_waits_for_the_engine(git_worktree: Path) -> None:
    """issue:0ec48d1391e6: a subagent's own tool calls never reach this gate, so Agent waits for the engine."""
    call = _tool(git_worktree, "Agent", {"description": "x", "prompt": "edit packages/a.py"})
    out = gate.gate_decision(call, environ=ACTIVE)
    assert _denied(out)
    assert "Agent" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert gate.gate_decision(call, environ={}) == {}
    path = gate.mark_path(git_worktree, "s1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_mark()))
    assert gate.gate_decision(call, environ=ACTIVE) == {}


def test_edit_git_metadata_denied(git_worktree: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    """File tools may not write git metadata or configuration before the engine answers (TASK-6695 review).

    A rewritten worktree ``commondir`` or a planted ``core.fsmonitor`` / ``diff.external`` runs through the allowed
    ``git status`` / ``git diff``.
    """
    outside = tmp_path_factory.mktemp("outside")
    targets = [
        outside / "main" / ".git" / "worktrees" / "wt" / "commondir",
        outside / "repo" / ".git" / "config",
        outside / "home" / ".gitconfig",
        outside / "home" / ".config" / "git" / "config",
        git_worktree / "sdd" / "r" / ".git" / "config",
        git_worktree / ".git",
    ]
    for target in targets:
        payload = _edit(git_worktree, str(target), tool="Write")
        assert _denied(gate.gate_decision(payload, environ=ACTIVE)), target
        assert gate.gate_decision(payload, environ={}) == {}, target
    plain = _edit(git_worktree, str(outside / "notes.txt"), tool="Write")
    assert gate.gate_decision(plain, environ=ACTIVE) == {}


def test_parrot_flags_cover_every_pre_engine_command() -> None:
    assert set(gate.PRE_ENGINE_PARROT_FLAGS) == set(gate.PRE_ENGINE_PARROT)
