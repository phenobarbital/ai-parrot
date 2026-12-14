"""Tests for the pre-auto-mode SDD shell-prefix runtime."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
import shlex

import pytest

from parrot.sdd.scripts import shell_prefix


def _write_policy(tmp_path: Path, **overrides: object) -> tuple[Path, dict[str, object]]:
    """Write a secure test policy and return it with its JSON document."""
    document: dict[str, object] = {
        "schema_version": 1,
        "mode": "legacy",
        "worktree": str(tmp_path),
        "hook_commands": ["echo hook-ran >&2; exit 0"],
        "mcp_argv": [["/bin/sleep", "2"]],
        "rtk": False,
    }
    document.update(overrides)
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    path.chmod(0o600)
    return path, document


def _capture_exec(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Capture shell-prefix exec calls without replacing this test process."""
    captured: dict[str, object] = {}

    def capture(executable: str, argv: list[str], environment: dict[str, str]) -> None:
        captured.update(executable=executable, argv=argv, environment=environment)

    monkeypatch.setattr(shell_prefix.os, "execvpe", capture)
    return captured


def test_hook_and_mcp_commands_pass_through_token_is_hook_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exact hook strings and MCP argv commands pass through; only the hook receives the policy token."""
    policy_path, _document = _write_policy(tmp_path)
    monkeypatch.setenv(shell_prefix.POLICY_ENV, str(policy_path))
    expected_token = hashlib.sha256(policy_path.read_bytes()).hexdigest()

    monkeypatch.setenv(shell_prefix.TOKEN_ENV, "inherited")
    for command, token in (("echo hook-ran >&2; exit 0", expected_token), ("/bin/sleep 2", None)):
        captured = _capture_exec(monkeypatch)
        shell_prefix.main([command])
        assert captured["argv"] == ["/bin/bash", "-c", command]
        assert captured["environment"].get(shell_prefix.TOKEN_ENV) == token


def test_bash_preamble_is_wrapped_in_legacy_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Claude Bash preamble stays unchanged inside the legacy wrapper."""
    policy_path, _document = _write_policy(tmp_path)
    monkeypatch.setenv(shell_prefix.POLICY_ENV, str(policy_path))
    monkeypatch.setenv(shell_prefix.TOKEN_ENV, "stale-token")
    preamble = "source /tmp/snapshot && eval 'pwd' < /dev/null && pwd -P >| /tmp/cwd"
    wrapped = ["bwrap", "--", "/bin/bash", "-c", preamble]
    monkeypatch.setattr(shell_prefix, "protected_argv", lambda cwd, argv: wrapped)
    captured = _capture_exec(monkeypatch)

    shell_prefix.main([preamble])

    assert captured["argv"] == wrapped
    assert shell_prefix.TOKEN_ENV not in captured["environment"]


def test_bash_preamble_runs_unchanged_in_native_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Native mode leaves a Bash preamble directly executable without a marker, in the task's environment."""
    policy_path, _document = _write_policy(tmp_path, mode="native")
    monkeypatch.setenv(shell_prefix.POLICY_ENV, str(policy_path))
    monkeypatch.setenv(shell_prefix.TOKEN_ENV, "stale-token")
    monkeypatch.setattr(shell_prefix, "task_environment", lambda arg, cwd: {"PYTHONPATH": "/task/src"})
    preamble = "source /tmp/snapshot && eval 'pwd' < /dev/null && pwd -P >| /tmp/cwd"
    captured = _capture_exec(monkeypatch)

    shell_prefix.main([preamble])

    assert captured["argv"] == ["/bin/bash", "-c", preamble]
    assert captured["environment"]["PYTHONPATH"] == "/task/src"
    assert shell_prefix.TOKEN_ENV not in captured["environment"]


def test_preamble_never_matches_allowlist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An allowlisted hook embedded in a preamble is still sandboxed."""
    policy_path, _document = _write_policy(tmp_path)
    monkeypatch.setenv(shell_prefix.POLICY_ENV, str(policy_path))
    preamble = "source /tmp/snapshot && echo hook-ran >&2; exit 0"
    wrapped = ["bwrap", "--", "/bin/bash", "-c", preamble]
    monkeypatch.setattr(shell_prefix, "protected_argv", lambda cwd, argv: wrapped)
    captured = _capture_exec(monkeypatch)

    shell_prefix.main([preamble])

    assert captured["argv"] == wrapped
    assert shell_prefix.TOKEN_ENV not in captured["environment"]


@pytest.mark.parametrize(
    "command",
    [
        "printf '%s' \"dollar:$HOME\"",
        "printf '%s\\n' 'it'\"'\"'s done' && printf second",
        "printf '%s' 'first line\nsecond line'",
    ],
)
def test_rtk_payload_round_trip(command: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A rewritten eval word remains a shell-equivalent single command argument."""
    preamble = f"true && eval {shlex.quote(command)} < /dev/null && true"
    monkeypatch.setattr(shell_prefix, "rtk_rewrite", lambda value: f":; {value}")

    rewritten = shell_prefix.rtk_payload(preamble)

    expected = subprocess.run(["/bin/bash", "-c", preamble], capture_output=True, text=True, check=False)
    actual = subprocess.run(["/bin/bash", "-c", rewritten], capture_output=True, text=True, check=False)
    assert actual.returncode == expected.returncode
    assert actual.stdout == expected.stdout
    assert actual.stderr == expected.stderr


def test_rtk_payload_leaves_unrecognised_input_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Malformed and ambiguous preambles do not invoke RTK or change bytes."""
    monkeypatch.setattr(shell_prefix, "rtk_rewrite", lambda value: pytest.fail(f"unexpected RTK call: {value}"))
    inputs = (
        "true && eval 'one' < /dev/null && eval 'two' < /dev/null",
        "true && eval 'missing stdin redirect' && true",
        "true && eval 'unterminated < /dev/null",
    )
    for value in inputs:
        assert shell_prefix.rtk_payload(value) == value


@pytest.mark.parametrize(
    ("command", "redirect"),
    [
        ("cd /task && git status", " < /dev/null"),
        ("cd /task && cat <<'EOF'\nit's here\nEOF", ""),
        ("cd /task && wc -l < README.md", ""),
    ],
)
def test_eval_payload_accepts_both_preamble_shapes(command: str, redirect: str) -> None:
    """Claude Code omits the stdin redirect when the command supplies its own stdin."""
    preamble = f"source /tmp/s || true && eval {shlex.quote(command)}{redirect} && pwd -P >| /tmp/cwd-1"
    payload = shell_prefix._eval_payload(preamble)
    assert payload is not None
    assert payload[1] == command


def test_task_environment_warns_only_for_an_unknown_bash_preamble(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Hooks and MCP servers are silent; an unreadable Bash preamble is reported, never blocked."""
    assert shell_prefix.task_environment("/usr/bin/server --stdio", tmp_path) == {}
    assert capsys.readouterr().err == ""
    for preamble in (
        "source /tmp/s && eval 'cd /task && true' ; new-suffix",
        "eval 'cd /task && true'",
        "source /tmp/s &&\neval 'cd /task && true' < /dev/null",
        "source /tmp/s && eval $'cd /task && true' < /dev/null && pwd -P >| /tmp/cwd-1",
    ):
        assert shell_prefix.task_environment(preamble, tmp_path) == {}
        assert "unrecognised Claude Code preamble" in capsys.readouterr().err


def test_task_environment_never_blocks_an_unresolvable_worktree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A call that no hook vetted still runs: in native mode the prefix is not the boundary."""
    preamble = "source /tmp/s && eval 'cd ~ && true' < /dev/null && pwd -P >| /tmp/cwd-1"
    assert shell_prefix.task_environment(preamble, tmp_path) == {}
    assert "PYTHONPATH was not adjusted" in capsys.readouterr().err


def test_rtk_payload_respects_switch_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """The global RTK switch leaves a recognised payload byte-identical."""
    value = "true && eval 'git status --short' < /dev/null && true"
    monkeypatch.setenv("PARROT_SANDBOX_RTK", "0")
    assert shell_prefix.rtk_payload(value) == value


def test_passthrough_is_never_rtk_rewritten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Allowlisted hook commands never enter the payload optimiser."""
    policy_path, _document = _write_policy(tmp_path, rtk=True)
    monkeypatch.setenv(shell_prefix.POLICY_ENV, str(policy_path))
    monkeypatch.setattr(shell_prefix, "rtk_payload", lambda value: pytest.fail(f"unexpected payload: {value}"))
    captured = _capture_exec(monkeypatch)

    shell_prefix.main(["echo hook-ran >&2; exit 0"])

    assert captured["argv"] == ["/bin/bash", "-c", "echo hook-ran >&2; exit 0"]


@pytest.mark.parametrize(
    ("arguments", "policy", "mode", "bwrap_missing"),
    [
        ([], None, 0o600, False),
        (["one", "two"], None, 0o600, False),
        (["echo safe"], None, 0o600, False),
        (["echo safe"], {"schema_version": 2}, 0o600, False),
        (["echo safe"], {}, 0o620, False),
        (["echo safe"], {}, 0o600, True),
    ],
)
def test_errors_exit_2_and_exec_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    policy: dict[str, object] | None,
    mode: int,
    bwrap_missing: bool,
) -> None:
    """Malformed invocations and policy files block execution with exit 2."""
    policy_path, document = _write_policy(tmp_path)
    if policy is not None:
        document.update(policy)
        policy_path.write_text(json.dumps(document), encoding="utf-8")
        policy_path.chmod(mode)
        monkeypatch.setenv(shell_prefix.POLICY_ENV, str(policy_path))
    if bwrap_missing:
        monkeypatch.setattr(
            shell_prefix, "protected_argv", lambda cwd, argv: (_ for _ in ()).throw(RuntimeError("bwrap missing"))
        )
    captured = _capture_exec(monkeypatch)

    with pytest.raises(SystemExit) as raised:
        shell_prefix.main(arguments)

    assert raised.value.code == 2
    assert captured == {}
    assert "sdd shell prefix:" in capsys.readouterr().err


def _assert_blocked(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], policy_path: Path) -> None:
    """Run the prefix against ``policy_path`` and require a fail-closed exit."""
    monkeypatch.setenv(shell_prefix.POLICY_ENV, str(policy_path))
    captured = _capture_exec(monkeypatch)

    with pytest.raises(SystemExit) as raised:
        shell_prefix.main(["echo safe"])

    assert raised.value.code == 2
    assert captured == {}
    assert "sdd shell prefix: invalid policy" in capsys.readouterr().err


@pytest.mark.parametrize("contents", ["{not json", "[]", '"text"', '{"schema_version": 1}', "\xff\xfe"])
def test_malformed_policy_contents_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], contents: str
) -> None:
    """A policy that is not one complete JSON object blocks execution."""
    policy_path = tmp_path / "policy.json"
    policy_path.write_bytes(contents.encode("latin-1"))
    policy_path.chmod(0o600)

    _assert_blocked(monkeypatch, capsys, policy_path)


@pytest.mark.parametrize(
    "overrides",
    [
        {"extra": True},
        {"schema_version": True},
        {"mode": "off"},
        {"worktree": "relative/path"},
        {"hook_commands": "echo hook"},
        {"mcp_argv": [["ok"], "not-a-list"]},
        {"mcp_argv": [[1]]},
        {"rtk": 1},
    ],
)
def test_policy_with_unknown_key_or_wrong_type_exit_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    overrides: dict[str, object],
) -> None:
    """Every schema field is checked; an unknown key or a wrong type blocks execution."""
    policy_path, _document = _write_policy(tmp_path, **overrides)

    _assert_blocked(monkeypatch, capsys, policy_path)


def test_symlinked_policy_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A valid policy reached through a symlink is refused: the link target could be swapped."""
    policy_path, _document = _write_policy(tmp_path)
    link = tmp_path / "link.json"
    link.symlink_to(policy_path)

    _assert_blocked(monkeypatch, capsys, link)


def test_script_mode_does_not_import_parrot() -> None:
    """Direct script-mode import needs only stdlib sibling modules."""
    scripts = Path(shell_prefix.__file__).parent
    result = subprocess.run(
        [
            sys.executable,
            "-E",
            "-s",
            "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); import shell_prefix; "
            "assert not any(name == 'parrot' or name.startswith('parrot.') for name in sys.modules)",
            str(scripts),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_eval_payload_regex_does_not_backtrack_exponentially() -> None:
    """A long run of escapes with no terminator must fail fast (CodeQL py/redos)."""
    started = time.perf_counter()
    assert shell_prefix._EVAL_PAYLOAD.search(" && eval " + "\\!" * 5000) is None
    assert time.perf_counter() - started < 5.0
    match = shell_prefix._EVAL_PAYLOAD.search(" && eval a\\ b\\!c < /dev/null")
    assert match is not None and match.group("word") == "a\\ b\\!c"
