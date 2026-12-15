"""Tests for the opt-in host read guards (TASK-3088, FEAT-543)."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from parrot_tools.tool_optimizations import hooks as hooks_module
from parrot_tools.tool_optimizations.hooks import (
    GuardPolicy,
    build_reason,
    count_lines_bounded,
    coverage_matrix,
    evaluate_scope,
    evaluate_shell,
    main,
    parse_shell_subset,
)
from parrot_tools.tool_optimizations.reader import count_lines_bounded as reader_count_lines


@pytest.fixture
def workspace(tmp_path):
    """A directory holding a large and a small source file."""
    (tmp_path / "big.py").write_text("".join(f"line{i}\n" for i in range(1, 401)))
    (tmp_path / "small.py").write_text("".join(f"line{i}\n" for i in range(1, 101)))
    (tmp_path / "sub").mkdir()
    return tmp_path


def _run(payload, *, host="claude", cwd=None):
    """Drive main() with a hook payload and return its stdout."""
    if cwd is not None:
        payload.setdefault("cwd", str(cwd))
    stdout = io.StringIO()
    code = main(["--host", host], stdin=io.StringIO(json.dumps(payload)), stdout=stdout)
    assert code == 0, "the guard must always exit 0"
    return stdout.getvalue()


def _read_payload(path, **tool_input):
    """Build a Claude Read payload."""
    return {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": str(path), **tool_input}}


def _bash_payload(command):
    """Build a Bash payload."""
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}


# --------------------------------------------------------------------------- #
# Structured Read
# --------------------------------------------------------------------------- #
def test_structured_read_of_large_file_is_denied(workspace):
    """A large unbounded Read is denied with an actionable reason."""
    out = _run(_read_payload(workspace / "big.py"), cwd=workspace)
    payload = json.loads(out)["hookSpecificOutput"]

    assert payload["hookEventName"] == "PreToolUse"
    assert payload["permissionDecision"] == "deny"
    reason = payload["permissionDecisionReason"]
    assert "parrot-bounded-source" in reason
    assert "source_read" in reason
    assert '"start_line": 1' in reason
    assert '"end_line": 350' in reason
    assert "next_line" in reason and "expected_sha256" in reason
    assert "big.py" in reason


def test_structured_read_bounded_or_small_is_allowed(workspace):
    """An explicit limit, or a small file, produces no decision at all."""
    assert _run(_read_payload(workspace / "big.py", limit=200), cwd=workspace) == ""
    assert _run(_read_payload(workspace / "small.py"), cwd=workspace) == ""


def test_structured_read_limit_above_threshold_is_denied(workspace):
    """A 'limit' larger than max_lines is not a bound."""
    assert _run(_read_payload(workspace / "big.py", limit=1000), cwd=workspace) != ""


def test_relative_path_is_resolved_against_cwd(workspace):
    """Hosts may send a repo-relative path."""
    assert _run(_read_payload("big.py"), cwd=workspace) != ""
    assert _run(_read_payload("small.py"), cwd=workspace) == ""


@pytest.mark.parametrize("content", ["instruction\n" * 400, "instruction " * 6000])
@pytest.mark.parametrize("absolute", [False, True])
def test_sdd_command_full_read_is_allowed(tmp_path: Path, content: str, absolute: bool) -> None:
    """Complete SDD instructions may exceed either threshold in both host tools."""
    command = tmp_path / ".claude/commands/sdd-task.md"
    command.parent.mkdir(parents=True)
    command.write_text(content)
    path = command if absolute else command.relative_to(tmp_path)
    assert _run(_read_payload(path), cwd=tmp_path) == ""
    assert _run(_bash_payload(f"cat {path}"), cwd=tmp_path) == ""


@pytest.mark.parametrize(
    "relative",
    ["sdd-task.md", ".claude/commands/other.md", ".claude/commands/sdd-task.py", ".claude/commands/sub/sdd-task.md"],
)
def test_sdd_exception_is_limited_to_command_markdown(tmp_path: Path, relative: str) -> None:
    """Similar names and nested files retain the normal read limits."""
    path = tmp_path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("line\n" * 400)
    assert _run(_read_payload(path), cwd=tmp_path) != ""
    assert _run(_bash_payload(f"cat {path}"), cwd=tmp_path) != ""


def test_sdd_command_symlink_does_not_exempt_source(workspace: Path) -> None:
    """An SDD-named symlink cannot exempt an ordinary large source file."""
    command = workspace / ".claude/commands/sdd-task.md"
    command.parent.mkdir(parents=True)
    command.symlink_to(workspace / "big.py")
    assert _run(_read_payload(command), cwd=workspace) != ""
    assert _run(_bash_payload(f"cat {command}"), cwd=workspace) != ""


def test_sdd_command_does_not_exempt_other_operands(workspace: Path) -> None:
    """A mixed shell read still denies its ordinary large file operand."""
    command = workspace / ".claude/commands/sdd-task.md"
    command.parent.mkdir(parents=True)
    command.write_text("instruction\n" * 400)
    assert _run(_bash_payload(f"cat {command} big.py"), cwd=workspace) != ""


# --------------------------------------------------------------------------- #
# Shell subset
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "command,denied",
    [
        ("cat big.py", True),
        ("cat small.py", False),
        ("head -n 50 big.py", False),
        ("head -50 big.py", False),
        ("head -400 big.py", True),
        ("head -n 400 big.py", True),
        ("tail -c 1000 big.py", False),
        ("tail big.py", False),
        ("head big.py", False),
        ("less big.py", True),
        ("more big.py", True),
        ("cat big.py | head -20", True),
        ("head -20 small.py | cat", False),
        ("/bin/cat big.py", True),
    ],
)
def test_shell_subset_decisions(workspace, command, denied):
    """The documented subset is intercepted; a pipe never excuses a big read."""
    out = _run(_bash_payload(command), cwd=workspace)
    assert bool(out) is denied, f"{command!r} produced {out!r}"


@pytest.mark.parametrize(
    "command",
    [
        "cat big.py; rm x",
        "cat big.py && echo done",
        "cat big.py || true",
        "cat $(echo big.py)",
        "cat `echo big.py`",
        "cat *.py",
        "cat < big.py",
        "cat big.py > out.txt",
        "sed -n '1,500p' big.py",
        "awk 'NR<500' big.py",
        "python -c \"open('big.py').read()\"",
        "xargs cat",
        "cat ~/big.py",
        "cat $HOME/big.py",
    ],
)
def test_coverage_gaps_make_no_decision(workspace, command):
    """Unrecognised forms leave host behaviour untouched — never a denial."""
    assert _run(_bash_payload(command), cwd=workspace) == ""


def test_stdin_operand_is_not_applicable(workspace):
    """An explicit '-' reads stdin, not a file."""
    assert _run(_bash_payload("cat -"), cwd=workspace) == ""


def test_multiple_operands_deny_on_the_large_one(workspace):
    """Every literal operand is evaluated."""
    assert _run(_bash_payload("cat small.py big.py"), cwd=workspace) != ""
    assert _run(_bash_payload("cat small.py small.py"), cwd=workspace) == ""


def test_parse_shell_subset_rejects_metacharacters():
    """The parser refuses anything it cannot reason about, before splitting."""
    assert parse_shell_subset("cat a.py") == [["cat", "a.py"]]
    assert parse_shell_subset("cat a.py | head -5") == [["cat", "a.py"], ["head", "-5"]]
    for command in ("cat a; b", "cat `x`", "cat $(x)", "cat *.py", "cat > x", "cat\nb", ""):
        assert parse_shell_subset(command) is None
    assert parse_shell_subset('cat "unterminated') is None


# --------------------------------------------------------------------------- #
# Robustness — the guard must never break a session
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "Read", "tool_input": {"file_path": "/nonexistent/nope.py"}},
        {"tool_name": "Read", "tool_input": {}},
        {"tool_name": "Bash", "tool_input": {}},
        {"tool_name": "Grep", "tool_input": {"pattern": "x"}},
        {"tool_name": "WebFetch", "tool_input": {"url": "https://example.com"}},
        {},
    ],
)
def test_unactionable_payloads_exit_quietly(workspace, payload):
    """Missing files, unknown tools and empty payloads produce no output."""
    assert _run(payload, cwd=workspace) == ""


def test_directory_path_is_not_applicable(workspace):
    """A directory is not a file read."""
    assert _run(_read_payload(workspace / "sub"), cwd=workspace) == ""


def test_malformed_stdin_exits_zero(workspace):
    """Non-JSON input can never crash the host."""
    stdout = io.StringIO()
    assert main(["--host", "claude"], stdin=io.StringIO("not json at all"), stdout=stdout) == 0
    assert stdout.getvalue() == ""


# --------------------------------------------------------------------------- #
# Hosts and configuration
# --------------------------------------------------------------------------- #
def test_hosts_use_structured_denial_keyword(workspace):
    """Codex's legacy top-level `block` is not a structured permission decision."""
    claude_payload = json.loads(_run(_bash_payload("cat big.py"), host="claude", cwd=workspace))
    codex_payload = json.loads(_run(_bash_payload("cat big.py"), host="codex", cwd=workspace))

    assert claude_payload["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert codex_payload["hookSpecificOutput"]["permissionDecision"] == "deny"

    # Everything else about the envelope is shared.
    assert claude_payload["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert codex_payload["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert (
        claude_payload["hookSpecificOutput"]["permissionDecisionReason"]
        == codex_payload["hookSpecificOutput"]["permissionDecisionReason"]
    )


def test_deny_value_table_matches_each_host_enum():
    """The refusal keyword table is explicit, not incidental."""
    from parrot_tools.tool_optimizations.hooks import DENY_VALUE

    assert DENY_VALUE == {"claude": "deny", "codex": "deny"}


def test_configured_thresholds_change_the_verdict(workspace):
    """`.parrot/tool-guards.json` drives the policy."""
    medium = workspace / "medium.py"
    medium.write_text("".join(f"line{i}\n" for i in range(1, 201)))
    assert _run(_read_payload(medium), cwd=workspace) == ""

    guards = workspace / ".parrot"
    guards.mkdir()
    (guards / "tool-guards.json").write_text(
        json.dumps({"max_lines": 100, "large_file_bytes": 64000, "reader_server": "my-reader", "tool": "source_read"})
    )
    out = _run(_read_payload(medium), cwd=workspace)
    assert out != ""
    assert "my-reader" in json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]


def test_broken_guard_config_falls_back_to_defaults(workspace):
    """A corrupt config must not disable the guard or crash it."""
    guards = workspace / ".parrot"
    guards.mkdir()
    (guards / "tool-guards.json").write_text("{ not json")
    assert GuardPolicy.load(workspace) == GuardPolicy()
    assert _run(_read_payload(workspace / "big.py"), cwd=workspace) != ""


# --------------------------------------------------------------------------- #
# Import weight and helper agreement
# --------------------------------------------------------------------------- #
def test_hook_import_is_dependency_light():
    """A hook runs on every tool call; it must not import pydantic or parrot."""
    code = (
        "import sys, parrot_tools.tool_optimizations.hooks as h;"
        "print('pydantic' in sys.modules,"
        " any(m == 'parrot' or m.startswith('parrot.') for m in sys.modules))"
    )
    env = dict(os.environ)
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env)
    assert result.stdout.strip() == "False False"


@pytest.mark.parametrize("count", [0, 1, 349, 350, 351])
def test_line_counter_agrees_with_the_reader(tmp_path, count):
    """The documented duplicate must not drift from the reader's version."""
    target = tmp_path / "f.txt"
    target.write_text("".join(f"l{i}\n" for i in range(count)))
    assert count_lines_bounded(target, 350) == reader_count_lines(target, 350)

    no_final_newline = tmp_path / "g.txt"
    no_final_newline.write_bytes(b"a\nb\nc")
    assert count_lines_bounded(no_final_newline, 350) == reader_count_lines(no_final_newline, 350)


# --------------------------------------------------------------------------- #
# Coverage matrix
# --------------------------------------------------------------------------- #
def test_coverage_matrix_is_honest_and_complete():
    """The published matrix must match what the tests above actually prove."""
    rows = {row["form"]: row for row in coverage_matrix()}
    assert all(set(row) == {"form", "covered", "note"} for row in rows.values())
    assert all(row["note"] for row in rows.values())

    covered = {form for form, row in rows.items() if row["covered"]}
    assert "Claude Read (file_path)" in covered
    assert "cat FILE" in covered
    assert "cat FILE | head -20" in covered

    for form in (
        "cat FILE; other",
        "cat $(echo FILE)",
        "cat *.py",
        "sed -n '1,500p' FILE",
        "python -c \"open('FILE').read()\"",
        "xargs cat",
        "heredoc (<<EOF)",
        "Codex write_stdin",
        "Grep / Glob",
        "WebFetch",
    ):
        assert form in rows, f"{form} missing from the coverage matrix"
        assert rows[form]["covered"] is False, f"{form} is claimed as covered but is not"


def test_build_reason_relativises_paths(tmp_path):
    """The suggested call uses a repo-relative path the reader will accept."""
    from parrot_tools.tool_optimizations.hooks import GuardDecision

    decision = GuardDecision(
        deny=True, path=str(tmp_path / "pkg" / "mod.py"), lines=400, size=9000, coverage="structured"
    )
    reason = build_reason(decision, GuardPolicy(), tmp_path)
    assert '"path": "pkg/mod.py"' in reason
    assert "400 lines" in reason


# --------------------------------------------------------------------------- #
# Fail-open regressions (found in adversarial review)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "command,why",
    [
        ("tail -n +1 big.py", "a signed count means 'from line 1 to EOF', not '1 line'"),
        ("tail -n +10 big.py", "signed counts are offsets, not bounds"),
        ("head -n -1 big.py", "a negative count means 'all but the last N lines'"),
        ("head --lines=999999 big.py", "the equals form is one token and was missed by a two-token parser"),
        ("head -n=999999 big.py", "short equals form"),
        ("tail -f big.py", "follow/streaming is not a bounded read"),
        ("head -c 999999 big.py", "a byte count above the threshold is not bounded"),
        ("cat -n big.py", "'-n' numbers lines for cat and takes NO value; it must not swallow the filename"),
        ("cat -b big.py", "same class of flag for cat"),
        ("more -n big.py", "'more' does not take a value for -n either"),
        ("less -N big.py", "'less' does not take a value for -N either"),
        ("cat -- big.py", "'--' ends flags; the operand after it must still be checked"),
    ],
)
def test_guard_does_not_fail_open(workspace, command, why):
    """Every one of these silently ALLOWED a large read before the fix.

    A guard that fails open is worse than no guard: it creates the
    impression of enforcement while the unbounded read proceeds.
    """
    assert _run(_bash_payload(command), cwd=workspace) != "", f"fail-open: {command} ({why})"


@pytest.mark.parametrize(
    "command",
    [
        "head -n 50 big.py",
        "head -50 big.py",
        "head --lines=50 big.py",
        "tail -c 1000 big.py",
        "head big.py",
        "tail big.py",
        "cat small.py",
        "cat -n small.py",
    ],
)
def test_genuinely_bounded_reads_are_still_allowed(workspace, command):
    """The fix must not turn legitimate bounded reads into denials."""
    assert _run(_bash_payload(command), cwd=workspace) == "", f"false denial: {command}"


def test_unrecognized_flags_are_not_assumed_bounded():
    """An unparsed flag means 'cannot reason about it', not 'safe'."""
    from parrot_tools.tool_optimizations.hooks import _is_bounded_invocation

    policy = GuardPolicy()
    assert _is_bounded_invocation(["head", "-n", "50", "f"], policy) is True
    assert _is_bounded_invocation(["head", "f"], policy) is True
    assert _is_bounded_invocation(["tail", "--follow", "f"], policy) is False
    assert _is_bounded_invocation(["tail", "-n", "+1", "f"], policy) is False
    assert _is_bounded_invocation(["head", "--retry", "f"], policy) is False


def test_file_operands_respect_per_program_flag_semantics():
    """Only head/tail consume a value after -n/-c."""
    from parrot_tools.tool_optimizations.hooks import _file_operands

    assert _file_operands(["cat", "-n", "big.py"], "cat") == ["big.py"]
    assert _file_operands(["head", "-n", "50", "big.py"], "head") == ["big.py"]
    assert _file_operands(["cat", "-"], "cat") is None
    assert _file_operands(["cat", "--", "-weird-name.py"], "cat") == ["-weird-name.py"]


# --------------------------------------------------------------------------- #
# FEAT-563 — test-scope guard (evaluate_scope)
# --------------------------------------------------------------------------- #
class _Outcome:
    def __init__(self, action, argvs=(), message=""):
        self.action, self.argvs, self.message = action, argvs, message


def test_scope_rewrite_denies_with_scoped_command(workspace, monkeypatch):
    def fake(command, *, worktree):
        return _Outcome("rewrite", (("pytest", "tests/test_a.py", "-q"),), "scoped"), None

    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (fake, workspace))
    out = json.loads(_run(_bash_payload("pytest packages/ai-parrot/tests"), host="codex", cwd=workspace))
    output = out["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    assert "pytest tests/test_a.py -q" in output["permissionDecisionReason"]


def test_scope_inactive_falls_back_to_read_guard(workspace, monkeypatch):
    def fake(command, *, worktree):
        return _Outcome("allow"), None

    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (fake, workspace))

    denied = json.loads(_run(_bash_payload("cat big.py"), host="codex", cwd=workspace))
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"

    harmless = _run(_bash_payload("pytest tests/test_a.py"), host="codex", cwd=workspace)
    assert harmless == ""


def test_scope_missing_kernel_is_silent(tmp_path):
    """A directory that is not a git repo (or has no kernel) → no decision, never an exception."""
    assert evaluate_scope("pytest packages/ai-parrot/tests", tmp_path) is None


def test_scope_verdict_denies_with_verdict_command(workspace, monkeypatch):
    """issue:805da8dd182e — the kernel's ``verdict`` is denied for codex, quoting the verdict command."""
    verdict_command = f"cd {workspace} && python scripts/sdd/select_tests.py --tier task --run --verdict"

    def fake(command, *, worktree):
        return _Outcome("verdict", (("python", "scripts/sdd/select_tests.py"),), "uses the verdict"), verdict_command

    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (fake, workspace))
    out = json.loads(_run(_bash_payload("pytest packages/ai-parrot/tests"), host="codex", cwd=workspace))
    output = out["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    assert verdict_command in output["permissionDecisionReason"]


def test_scope_real_kernel_verdict_is_denied(tmp_path, monkeypatch):
    """The hook and the real kernel agree on the action vocabulary (spec G4)."""
    # Lazy: the other tests of this module must not depend on importing the kernel through `parrot`.
    from parrot.flows.dev_loop.test_scope import guard as guard_mod
    from parrot.flows.dev_loop.test_scope.datatypes import Invocation, ScopePlan

    plan = ScopePlan(
        tier="task",
        invocations=(Invocation(distribution="a", argv=("pytest", "a.py"), targets=()),),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    # Patch the same module object whose guard_bash the hook receives.
    monkeypatch.setattr(guard_mod, "_task_plan", lambda worktree: plan)
    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (guard_mod.guard_bash, tmp_path))
    decision = evaluate_scope("pytest packages/ai-parrot/tests", tmp_path)
    assert decision is not None
    assert decision.deny
    assert "scripts/sdd/select_tests.py" in decision.reason
    # Split the quoted command off after "Run the scoped command instead: " and assert evaluate_scope(quoted, tmp_path) is None
    quoted = decision.reason.split("Run the scoped command instead: ", 1)[1]
    assert evaluate_scope(quoted, tmp_path) is None


def test_scope_verdict_without_command_joins_argvs(workspace, monkeypatch):
    """When guard_bash returns None as the second value, argvs are joined with &&."""

    def fake(command, *, worktree):
        return _Outcome("verdict", (("python", "x.py"), ("pytest", "a.py")), "m"), None

    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (fake, workspace))
    out = json.loads(_run(_bash_payload("pytest packages/ai-parrot/tests"), host="codex", cwd=workspace))
    output = out["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    assert "python x.py && pytest a.py" in output["permissionDecisionReason"]


def test_scope_block_denies_with_message(workspace, monkeypatch):
    """A block outcome is denied with its message as the reason."""

    def fake(command, *, worktree):
        return _Outcome("block", (), "no scoped tests"), None

    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (fake, workspace))
    out = json.loads(_run(_bash_payload("pytest packages/ai-parrot/tests"), host="codex", cwd=workspace))
    output = out["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    assert output["permissionDecisionReason"] == "no scoped tests"


def test_scope_guard_error_is_silent(workspace, monkeypatch):
    """A guard_bash exception is silent — the hook does not break the session."""

    def fake(command, *, worktree):
        raise RuntimeError("guard failed")

    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (fake, workspace))
    assert _run(_bash_payload("pytest packages/ai-parrot/tests"), host="codex", cwd=workspace) == ""
