"""Tests for ``parrot.sdd.scripts.coder_preflight`` (HOTFIX-worker-coder-fallback-gate-1).

Each fixture builds a fake primary checkout: a real linked-worktree Git layout (so
``native_claude_sandbox._native_roots`` resolves it) whose ``.mcp.json`` points at a fake stdio MCP
server script run with ``sys.executable``. The fake servers cover the reachable, banner, paginated,
missing-tool, immediate-exit, silent and JSON-RPC-error cases.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

from parrot.sdd.scripts import coder_preflight

#: Fake server answering initialize + tools/list with both required tools.
SERVER_OK = textwrap.dedent("""
    import json
    import sys

    TOOLS = ["coder_begin_execution", "coder_plan", "coder_run_chunk"]

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = message.get("method")
        if method == "initialize":
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "serverInfo": {"name": "fake", "version": "0"},
            }}), flush=True)
        elif method == "tools/list":
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {
                "tools": [{"name": name} for name in TOOLS],
            }}), flush=True)
    """)

#: Fake server printing non-JSON banner lines before the protocol starts.
SERVER_BANNER = (
    "import sys\nprint('navconfig: loading environment')\nprint('{\"not\": \"a response\"}')\nsys.stdout.flush()\n"
    + SERVER_OK.replace("import sys\n", "", 1)
)

#: Fake server paginating tools/list through nextCursor.
SERVER_PAGINATED = textwrap.dedent("""
    import json
    import sys

    PAGES = {
        None: (["coder_begin_execution"], "page-2"),
        "page-2": (["coder_plan"], None),
    }

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = message.get("method")
        if method == "initialize":
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {
                "protocolVersion": "2025-06-18", "capabilities": {},
            }}), flush=True)
        elif method == "tools/list":
            cursor = (message.get("params") or {}).get("cursor")
            names, next_cursor = PAGES[cursor]
            result = {"tools": [{"name": name} for name in names]}
            if next_cursor is not None:
                result["nextCursor"] = next_cursor
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
    """)

#: Fake server exposing only one of the required tools.
SERVER_MISSING_TOOL = SERVER_OK.replace(
    'TOOLS = ["coder_begin_execution", "coder_plan", "coder_run_chunk"]',
    'TOOLS = ["coder_begin_execution"]',
)

#: Fake server exiting at once with a stderr diagnostic.
SERVER_EXIT = "import sys\nsys.stderr.write('boom: cannot start\\n')\nsys.stderr.flush()\nsys.exit(3)\n"

#: Fake server that never answers anything.
SERVER_SILENT = textwrap.dedent("""
    import sys
    import time

    sys.stderr.write(f"PID {__import__('os').getpid()}\\n")
    sys.stderr.flush()
    while True:
        time.sleep(60)
    """)

#: Fake server answering initialize with a JSON-RPC error.
SERVER_INIT_ERROR = textwrap.dedent("""
    import json
    import sys

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if message.get("method") == "initialize":
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "error": {
                "code": -32600, "message": "unsupported protocol version",
            }}), flush=True)
    """)


@dataclass
class FakePrimary:
    """A fake linked worktree whose primary checkout's ``.mcp.json`` points at a fake server."""

    worktree: Path
    env: dict[str, str]
    primary: Path


def _make_fake_primary(tmp_path: Path, server_script: str, *, mcp_config: dict | None = None) -> FakePrimary:
    """Build primary + linked-worktree Git layout and a ``.mcp.json`` entry for the fake server."""
    primary = tmp_path / "primary"
    primary.mkdir()
    server_path = primary / "fake_server.py"
    server_path.write_text(server_script)
    subprocess.run(["git", "init", "-q"], cwd=primary, check=True, capture_output=True)
    # A worktree can only be added once HEAD resolves: seed one empty commit.
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=test@example.com",
            "-c",
            "user.name=test",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "seed",
        ],
        cwd=primary,
        check=True,
        capture_output=True,
    )
    worktree = primary / "pool" / "worker"
    subprocess.run(
        ["git", "worktree", "add", "-q", "--detach", str(worktree)],
        cwd=primary,
        check=True,
        capture_output=True,
    )
    if mcp_config is None:
        mcp_config = {
            "mcpServers": {
                "parrot-sdd-coder": {
                    "command": "${FAKE_PYTHON}",
                    "args": ["${FAKE_SERVER}", "--config", "${MISSING:-fallback.yaml}"],
                    "env": {"FAKE_MARKER": "${FAKE_PYTHON}"},
                }
            }
        }
    (primary / ".mcp.json").write_text(json.dumps(mcp_config))
    env = {"FAKE_PYTHON": sys.executable, "FAKE_SERVER": str(server_path)}
    return FakePrimary(worktree=worktree, env=env, primary=primary)


@pytest.fixture()
def fake_primary(tmp_path: Path) -> FakePrimary:
    """Primary checkout whose fake server answers with both required tools."""
    return _make_fake_primary(tmp_path, SERVER_OK)


@pytest.fixture()
def fake_primary_silent(tmp_path: Path) -> FakePrimary:
    """Primary checkout whose fake server never answers."""
    return _make_fake_primary(tmp_path, SERVER_SILENT)


def test_reachable_server(fake_primary: FakePrimary) -> None:
    result = coder_preflight.run_coder_preflight(fake_primary.worktree, environ=fake_primary.env, timeout_s=10)
    assert result.reachable and set(coder_preflight.REQUIRED_TOOLS) <= set(result.tools)
    assert result.env_value() == "reachable"
    assert result.elapsed_s > 0


def test_banner_lines_are_ignored(tmp_path: Path) -> None:
    fake = _make_fake_primary(tmp_path, SERVER_BANNER)
    result = coder_preflight.run_coder_preflight(fake.worktree, environ=fake.env, timeout_s=10)
    assert result.reachable, result.reason


def test_paginated_tools_list_is_followed(tmp_path: Path) -> None:
    fake = _make_fake_primary(tmp_path, SERVER_PAGINATED)
    result = coder_preflight.run_coder_preflight(fake.worktree, environ=fake.env, timeout_s=10)
    assert result.reachable, result.reason
    assert set(coder_preflight.REQUIRED_TOOLS) <= set(result.tools)


def test_missing_entry_is_not_configured(tmp_path: Path) -> None:
    fake = _make_fake_primary(tmp_path, SERVER_OK, mcp_config={"mcpServers": {}})
    result = coder_preflight.run_coder_preflight(fake.worktree, environ=fake.env, timeout_s=10)
    assert not result.reachable
    assert result.reason == "not_configured"
    assert result.env_value() == "unreachable:not_configured"


def test_missing_required_tool(tmp_path: Path) -> None:
    fake = _make_fake_primary(tmp_path, SERVER_MISSING_TOOL)
    result = coder_preflight.run_coder_preflight(fake.worktree, environ=fake.env, timeout_s=10)
    assert not result.reachable
    assert result.reason == "missing_tools:coder_plan"
    assert "coder_begin_execution" in result.tools


def test_server_exiting_at_once(tmp_path: Path) -> None:
    fake = _make_fake_primary(tmp_path, SERVER_EXIT)
    result = coder_preflight.run_coder_preflight(fake.worktree, environ=fake.env, timeout_s=10)
    assert not result.reachable
    assert result.reason.startswith("exited:3"), result.reason
    assert "boom: cannot start" in result.reason


def test_timeout_kills_server(fake_primary_silent: FakePrimary) -> None:
    result = coder_preflight.run_coder_preflight(
        fake_primary_silent.worktree, environ=fake_primary_silent.env, timeout_s=1
    )
    assert not result.reachable and result.reason.startswith("timeout:")
    assert result.elapsed_s < 30  # shutdown ladder bounded, nowhere near the 60s sleeps of the server
    # No server process survives the probe: the fake server recorded its pid on stderr, and the
    # process group kill must have removed it even after the timeout.
    probe = subprocess.run(["pgrep", "-f", "fake_server.py"], capture_output=True, text=True, check=False)
    survivors = [pid for pid in probe.stdout.split() if int(pid) != os.getpid()]
    assert survivors == [], f"fake server survived the probe: {survivors}"


def test_spawn_failed(tmp_path: Path) -> None:
    fake = _make_fake_primary(
        tmp_path,
        SERVER_OK,
        mcp_config={
            "mcpServers": {
                "parrot-sdd-coder": {
                    "command": str(tmp_path / "definitely-not-a-real-binary"),
                    "args": [],
                }
            }
        },
    )
    result = coder_preflight.run_coder_preflight(fake.worktree, environ=fake.env, timeout_s=10)
    assert not result.reachable
    assert result.reason.startswith("spawn_failed:"), result.reason


def test_initialize_error_is_protocol(tmp_path: Path) -> None:
    fake = _make_fake_primary(tmp_path, SERVER_INIT_ERROR)
    result = coder_preflight.run_coder_preflight(fake.worktree, environ=fake.env, timeout_s=10)
    assert not result.reachable
    assert result.reason.startswith("protocol:"), result.reason
    assert "unsupported protocol version" in result.reason


def test_variables_are_expanded(fake_primary: FakePrimary) -> None:
    """${VAR} in command/args/env expands from the passed environ; the probe only succeeds then."""
    result = coder_preflight.run_coder_preflight(fake_primary.worktree, environ=fake_primary.env, timeout_s=10)
    assert result.reachable, result.reason
    # Without the variables the same entry cannot spawn.
    result = coder_preflight.run_coder_preflight(fake_primary.worktree, environ={}, timeout_s=10)
    assert not result.reachable
    assert result.reason.startswith("spawn_failed:"), result.reason


def test_env_value_is_single_line_and_capped() -> None:
    reason = "line one\nline two\x00 " + "x" * 500
    result = coder_preflight.PreflightResult(reachable=False, reason=reason)
    value = result.env_value()
    assert value.startswith("unreachable:")
    assert "\n" not in value and "\x00" not in value
    assert len(value) <= len("unreachable:") + 200


def test_cli_json_exit_codes(
    fake_primary: FakePrimary,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    # main() has no environ parameter: the CLI inherits the process environment.
    monkeypatch.setenv("FAKE_PYTHON", fake_primary.env["FAKE_PYTHON"])
    monkeypatch.setenv("FAKE_SERVER", fake_primary.env["FAKE_SERVER"])
    code = coder_preflight.main(["--worktree", str(fake_primary.worktree), "--json", "--timeout", "10"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["reachable"] is True
    assert set(coder_preflight.REQUIRED_TOOLS) <= set(payload["tools"])

    # A worktree whose primary has no parrot-sdd-coder entry is unreachable: exit 3.
    no_entry = _make_fake_primary(tmp_path_factory.mktemp("no-entry"), SERVER_OK, mcp_config={"mcpServers": {}})
    code = coder_preflight.main(["--worktree", str(no_entry.worktree), "--json", "--timeout", "10"])
    assert code == 3
    payload = json.loads(capsys.readouterr().out)
    assert payload["reachable"] is False
    assert payload["reason"] == "not_configured"


def test_cli_outside_a_linked_worktree_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A primary checkout is not a worker worktree: exit 2 with a message, never a traceback or a verdict."""
    primary = tmp_path / "primary"
    primary.mkdir()
    subprocess.run(["git", "init", "-q", str(primary)], check=True, capture_output=True)
    code = coder_preflight.main(["--worktree", str(primary), "--json", "--timeout", "10"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "linked worker worktree" in captured.err


def test_cli_plain_line(
    fake_primary: FakePrimary, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FAKE_PYTHON", fake_primary.env["FAKE_PYTHON"])
    monkeypatch.setenv("FAKE_SERVER", fake_primary.env["FAKE_SERVER"])
    code = coder_preflight.main(["--worktree", str(fake_primary.worktree), "--timeout", "10"])
    assert code == 0
    line = capsys.readouterr().out.strip()
    assert line.startswith("parrot-sdd-coder preflight: reachable (")
    assert "tools," in line


def test_malformed_timeout_env_falls_back(fake_primary: FakePrimary, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(coder_preflight.TIMEOUT_ENV, "not-a-number")
    assert coder_preflight._resolve_timeout(None, dict(os.environ)) == coder_preflight.DEFAULT_TIMEOUT_S
    assert coder_preflight._resolve_timeout(2.5, dict(os.environ)) == 2.5
