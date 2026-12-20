"""Tests for the launcher's coder preflight wiring (HOTFIX-worker-coder-fallback-gate-2).

``feature_launcher._coder_preflight`` runs the task-1 MCP handshake on the host before a new
session starts, exports its verdict as ``PARROT_SDD_CODER_PREFLIGHT`` plus a default
``MCP_TIMEOUT`` into the worker environment, and prints one stderr line. These tests stub
``coder_preflight.run_coder_preflight`` so no real MCP server ever starts.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

from parrot.flows.dev_loop import feature_launcher as launcher
from parrot.sdd.scripts import coder_preflight


@pytest.fixture(autouse=True)
def _no_real_sandbox_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sandbox preflight is not under test here; never probe the real host."""
    monkeypatch.setattr(launcher, "_preflight_sandbox", lambda worktree, domains: None)


@pytest.fixture(autouse=True)
def _restore_sandbox_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """``launch(sandbox=...)`` writes ``os.environ`` directly; restore it after each test."""
    monkeypatch.setenv(launcher.native_claude_sandbox.MODE_ENV, "required")
    monkeypatch.delenv(launcher.native_claude_sandbox.MODE_ENV)


def _stub_result(
    monkeypatch: pytest.MonkeyPatch, result: coder_preflight.PreflightResult
) -> list[tuple[Path, dict[str, str]]]:
    """Replace ``run_coder_preflight`` with a recorder returning ``result``."""
    calls: list[tuple[Path, dict[str, str]]] = []

    def fake(worktree: Path, *, environ: dict[str, str] | None = None, timeout_s: float | None = None):
        calls.append((worktree, dict(environ or {})))
        return result

    monkeypatch.setattr(coder_preflight, "run_coder_preflight", fake)
    return calls


def test_reachable_env_and_line(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A reachable verdict exports ``reachable`` and reports the tool count and elapsed time."""
    _stub_result(
        monkeypatch,
        coder_preflight.PreflightResult(
            reachable=True, tools=("coder_begin_execution", "coder_plan", "coder_run_chunk"), elapsed_s=2.34
        ),
    )
    env: dict[str, str] = {}
    line = launcher._coder_preflight(tmp_path, env)
    assert env["PARROT_SDD_CODER_PREFLIGHT"] == "reachable"
    assert env["MCP_TIMEOUT"] == "90000"
    assert line == "launch-worker: parrot-sdd-coder preflight: reachable (3 tools, 2.3s)"
    assert "WARNING" not in line


def test_unreachable_env_and_warning(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An unreachable verdict exports ``unreachable:<reason>`` and warns about the fallback."""
    _stub_result(monkeypatch, coder_preflight.PreflightResult(reachable=False, reason="timeout:90s"))
    env: dict[str, str] = {}
    line = launcher._coder_preflight(tmp_path, env)
    assert env["PARROT_SDD_CODER_PREFLIGHT"] == "unreachable:timeout:90s"
    assert env["MCP_TIMEOUT"] == "90000" and "WARNING" in line
    assert line == (
        "launch-worker: WARNING parrot-sdd-coder preflight: unreachable (timeout:90s); "
        "the worker will run the sequential fallback"
    )


def test_operator_mcp_timeout_is_kept(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """``MCP_TIMEOUT`` defaults to 90000 only when the operator did not set it."""
    _stub_result(monkeypatch, coder_preflight.PreflightResult(reachable=True, tools=("coder_plan",)))
    env: dict[str, str] = {"MCP_TIMEOUT": "60000"}
    launcher._coder_preflight(tmp_path, env)
    assert env["MCP_TIMEOUT"] == "60000"


def test_preflight_exception_is_an_explicit_unreachable_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A raising preflight never crashes the launch: the verdict names the exception type."""

    def boom(worktree: Path, *, environ: dict[str, str] | None = None, timeout_s: float | None = None):
        raise RuntimeError("handshake blew up")

    monkeypatch.setattr(coder_preflight, "run_coder_preflight", boom)
    env: dict[str, str] = {}
    line = launcher._coder_preflight(tmp_path, env)
    assert env["PARROT_SDD_CODER_PREFLIGHT"] == "unreachable:preflight_error:RuntimeError"
    assert env["MCP_TIMEOUT"] == "90000"
    assert "WARNING" in line and "preflight_error:RuntimeError" in line


def test_tmux_forwards_mcp_timeout() -> None:
    """``MCP_TIMEOUT`` rides the tmux ``-e`` pairs next to the ``PARROT_SDD_`` prefix rule."""
    assignments = launcher._tmux_environment({"MCP_TIMEOUT": "60000", "PARROT_SDD_CODER_PREFLIGHT": "reachable"})
    assert "MCP_TIMEOUT=60000" in assignments
    assert "PARROT_SDD_CODER_PREFLIGHT=reachable" in assignments


# --- _launch wiring ----------------------------------------------------------------------------------------


def _primary(tmp_path: Path) -> Path:
    """Create a minimal primary checkout with one feature index."""
    primary = tmp_path / "primary"
    (primary / ".git").mkdir(parents=True)
    index = primary / "sdd" / "tasks" / "index" / "sandbox.json"
    index.parent.mkdir(parents=True)
    index.write_text(
        json.dumps({"feature": "sandbox", "feature_id": "FEAT-768", "spec": "sdd/specs/sandbox.md"}),
        encoding="utf-8",
    )
    return primary


def _launch_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stub every host-preparation step except the coder preflight; return the worktree."""
    primary = _primary(tmp_path)
    worktree = tmp_path / "feature"
    worktree.mkdir()
    monkeypatch.chdir(primary)
    monkeypatch.setenv("PWD", str(primary))
    monkeypatch.setattr(launcher, "tmux_session_exists", lambda name: False)
    monkeypatch.setattr(launcher, "ensure_feature_worktree", lambda checkout, ref: worktree)
    monkeypatch.setattr(launcher, "_enable_push_protection", lambda wt: "push protection stubbed")
    monkeypatch.setattr(launcher, "_defer_commit_signing", lambda wt: None)
    return worktree


def test_new_launch_prints_one_preflight_line_and_exports_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The foreground worker env carries the verdict and the default timeout; stderr shows one line."""
    worktree = _launch_host(tmp_path, monkeypatch)
    calls = _stub_result(
        monkeypatch, coder_preflight.PreflightResult(reachable=True, tools=("coder_plan",), elapsed_s=1.0)
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        launcher.native_claude_sandbox, "launch_worker", lambda argv, **kwargs: captured.update(kwargs) or 0
    )
    result = launcher.launch(
        "FEAT-768",
        tmux=False,
        detach=False,
        sandbox="legacy",
        allowed_domains=(),
        no_upstream=True,
        claude_args=(),
        base_env={"PATH": "/usr/bin"},
    )
    assert result == 0
    assert calls == [(worktree, {"PATH": "/usr/bin", "PARROT_SDD_SANDBOX_MODE": "legacy"})]
    worker_env = captured["base_env"]
    assert isinstance(worker_env, dict)
    assert worker_env["PARROT_SDD_CODER_PREFLIGHT"] == "reachable"
    assert worker_env["MCP_TIMEOUT"] == "90000"
    lines = [line for line in capsys.readouterr().err.splitlines() if "coder preflight" in line]
    assert lines == ["launch-worker: parrot-sdd-coder preflight: reachable (1 tools, 1.0s)"]


def test_launch_preflight_exception_still_launches_with_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A raising preflight warns, exports ``unreachable:preflight_error:<Type>`` and the worker starts."""

    def boom(worktree: Path, *, environ: dict[str, str] | None = None, timeout_s: float | None = None):
        raise OSError("no .mcp.json here")

    monkeypatch.setattr(coder_preflight, "run_coder_preflight", boom)
    _launch_host(tmp_path, monkeypatch)
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        launcher.native_claude_sandbox, "launch_worker", lambda argv, **kwargs: captured.update(kwargs) or 0
    )
    result = launcher.launch(
        "FEAT-768",
        tmux=False,
        detach=False,
        sandbox="legacy",
        allowed_domains=(),
        no_upstream=True,
        claude_args=(),
        base_env={"PATH": "/usr/bin"},
    )
    assert result == 0
    worker_env = captured["base_env"]
    assert isinstance(worker_env, dict)
    assert worker_env["PARROT_SDD_CODER_PREFLIGHT"] == "unreachable:preflight_error:OSError"
    err = capsys.readouterr().err
    assert "WARNING parrot-sdd-coder preflight: unreachable (preflight_error:OSError" in err


def test_attach_to_existing_session_runs_no_preflight(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The early attach-to-existing-tmux-session return never reaches the preflight."""
    primary = _primary(tmp_path)
    monkeypatch.chdir(primary)
    monkeypatch.setenv("PWD", str(primary))
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setattr(launcher, "tmux_session_exists", lambda name: True)
    monkeypatch.setattr(
        coder_preflight, "run_coder_preflight", lambda *args, **kwargs: pytest.fail("preflight must not run")
    )
    monkeypatch.setattr(launcher, "_coder_preflight", lambda *args: pytest.fail("preflight must not run"))
    execs: list[list[str]] = []
    monkeypatch.setattr(launcher.os, "execvp", lambda file, args: execs.append(args))
    launcher.launch(
        "FEAT-768", tmux=True, detach=False, sandbox=None, allowed_domains=(), no_upstream=False, claude_args=()
    )
    assert execs == [["tmux", "attach-session", "-t", "sdd-feat-768-sandbox"]]


def test_tmux_new_session_forwards_the_verdict_and_mcp_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The tmux ``-e`` pairs carry ``PARROT_SDD_CODER_PREFLIGHT`` (prefix rule) and ``MCP_TIMEOUT``."""
    _launch_host(tmp_path, monkeypatch)
    _stub_result(monkeypatch, coder_preflight.PreflightResult(reachable=True, tools=("coder_plan",)))
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "/usr/bin/tmux" if name == "tmux" else None)
    monkeypatch.setattr(launcher.native_claude_sandbox, "sandbox_platform", lambda: "linux")
    seen: dict[str, object] = {}

    def fake_run(argv: list[str], *, cwd: Path, env: object = None) -> subprocess.CompletedProcess[str]:
        if argv[:2] == ["tmux", "new-session"]:
            seen["argv"] = list(argv)
        if argv[:2] == ["tmux", "display-message"]:
            return subprocess.CompletedProcess(argv, 0, "0|||claude\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(launcher, "_run", fake_run)
    result = launcher.launch(
        "FEAT-768",
        tmux=True,
        detach=True,
        sandbox="legacy",
        allowed_domains=(),
        no_upstream=True,
        claude_args=(),
        base_env={"PATH": "/usr/bin", "MCP_TIMEOUT": "60000"},
    )
    assert result == 0
    command = seen["argv"]
    assert isinstance(command, list)
    assert "PARROT_SDD_CODER_PREFLIGHT=reachable" in command
    assert "MCP_TIMEOUT=60000" in command  # the operator value is kept, not the 90000 default
