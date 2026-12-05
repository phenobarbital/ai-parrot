"""FEAT-966 guards: agy preflight and live opt-in gate."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from parrot.flows.dev_loop import (
    DevelopmentOutput,
    DispatchExecutionError,
    GoogleCodingDispatchProfile,
    GoogleCodingDispatcher,
)
from parrot.flows.dev_loop.models import ResearchOutput


def _install_hook(root: Path, *, matcher: str = "run_command|write_file|edit_file", script: bool = True) -> None:
    """Write the managed agy hook in launcher form under ``root``."""
    hooks = {
        "parrot-sdd-permissions": {
            "PreToolUse": [
                {
                    "matcher": matcher,
                    "hooks": [{"type": "command", "command": "sh scripts/sdd/agy_hook.sh"}],
                }
            ]
        }
    }
    (root / ".agents").mkdir(parents=True, exist_ok=True)
    (root / ".agents" / "hooks.json").write_text(json.dumps(hooks), encoding="utf-8")
    if script:
        hook = root / "scripts" / "sdd" / "agy_hook.sh"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/bin/sh\n", encoding="utf-8")


def _dispatcher() -> GoogleCodingDispatcher:
    """Return a dispatcher whose nominal binary is not the community snap."""
    return GoogleCodingDispatcher(
        max_concurrent=1,
        redis_url="redis://localhost:6379/0",
        stream_ttl_seconds=60,
        agy_bin="agy",
    )


@pytest.mark.asyncio
async def test_preflight_missing_hook_no_process(tmp_path: Path, monkeypatch) -> None:
    """An absent attempt hook fails before schema materialization or process creation."""
    dispatcher = _dispatcher()
    create_process = AsyncMock()
    publish_event = AsyncMock()
    monkeypatch.setattr(dispatcher, "_create_process", create_process)
    monkeypatch.setattr(dispatcher, "_publish_event", publish_event)
    monkeypatch.setattr(
        "parrot.flows.dev_loop.dispatchers.google_coding.conf.WORKTREE_BASE_PATH",
        str(tmp_path),
    )
    brief = ResearchOutput(
        jira_issue_key="OPS-1",
        spec_path="sdd/specs/x.spec.md",
        feat_id="FEAT-966",
        branch_name="feat-966",
        worktree_path=str(tmp_path),
        log_excerpts=[],
    )

    with pytest.raises(DispatchExecutionError, match="not installed") as exc_info:
        await dispatcher.dispatch(
            brief=brief,
            profile=GoogleCodingDispatchProfile(),
            output_model=DevelopmentOutput,
            run_id="preflight",
            node_id="development",
            cwd=str(tmp_path),
        )

    create_process.assert_not_awaited()
    assert str(tmp_path) in str(exc_info.value)
    assert "parrot sdd install --host google" in str(exc_info.value)
    failed_event = publish_event.await_args_list[-1].kwargs
    assert failed_event["kind"] == "dispatch.failed"
    assert failed_event["payload"]["error_class"] == "AgyPreflightError"


def test_preflight_stale_hook_no_process(tmp_path: Path) -> None:
    """A stale hook matcher is refused before a process can start."""
    _install_hook(tmp_path, matcher="run_command")

    with pytest.raises(DispatchExecutionError, match="stale"):
        _dispatcher()._preflight_agy(str(tmp_path), GoogleCodingDispatchProfile())


def test_preflight_unrunnable_hook_no_process(tmp_path: Path) -> None:
    """A launcher-form hook without its script is refused."""
    _install_hook(tmp_path, script=False)

    with pytest.raises(DispatchExecutionError, match="not runnable"):
        _dispatcher()._preflight_agy(str(tmp_path), GoogleCodingDispatchProfile())


def test_main_checkout_hook_does_not_mask_attempt(tmp_path: Path) -> None:
    """A valid hook in a different checkout never authorizes this attempt."""
    _install_hook(tmp_path / "main")
    attempt = tmp_path / "attempt"
    attempt.mkdir()

    with pytest.raises(DispatchExecutionError, match=str(attempt)):
        _dispatcher()._preflight_agy(str(attempt), GoogleCodingDispatchProfile())


def test_preflight_refuses_snap(tmp_path: Path) -> None:
    """The community snap is refused before the attempt hook is considered."""
    _install_hook(tmp_path)
    snap = tmp_path / "agy"
    snap.write_text("#!/bin/sh\nsnap run antigravity\n", encoding="utf-8")
    dispatcher = _dispatcher()
    dispatcher.resolved_bin = str(snap)

    with pytest.raises(DispatchExecutionError, match="official agy"):
        dispatcher._preflight_agy(str(tmp_path), GoogleCodingDispatchProfile())


LIVE_MODULE = Path(__file__).parent / "test_antigravity_live.py"


@pytest.mark.parametrize("flag", [None, "0"])
@pytest.mark.parametrize("extra", [[], ["-m", "live"]])
def test_live_gate_skips_without_flag(flag, extra, tmp_path: Path) -> None:
    """Flag unset or 0: plain pytest and `pytest -m live` skip the live module; nothing runs."""
    # Credentials and an `agy` are discoverable, so only the flag keeps the probes inert.
    marker = tmp_path / "agy-started"
    agy = tmp_path / "agy"
    agy.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
    agy.chmod(0o755)
    report = tmp_path / "verdict.json"
    env = dict(os.environ)
    env.pop("PARROT_TEST_LIVE_ANTIGRAVITY", None)
    if flag is not None:
        env["PARROT_TEST_LIVE_ANTIGRAVITY"] = flag
    env.update(
        PATH=f"{tmp_path}{os.pathsep}{env.get('PATH', '')}",
        GEMINI_API_KEY="not-a-real-key",
        GOOGLE_API_KEY="not-a-real-key",
        PARROT_LIVE_ANTIGRAVITY_REPORT=str(report),
    )

    completed = subprocess.run(
        [sys.executable, "-m", "pytest", str(LIVE_MODULE), "-q", "-p", "no:cacheprovider", *extra],
        env=env,
        cwd=Path(__file__).resolve().parents[5],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    summary = completed.stdout.strip().splitlines()[-1]
    assert "skipped" in summary, completed.stdout
    assert "passed" not in summary and "failed" not in summary, completed.stdout
    assert not marker.exists()
    assert not report.exists()


def test_live_collection_is_offline(monkeypatch) -> None:
    """Importing the live module with the flag set performs no network or subprocess activity."""
    attempts: list[str] = []

    def _forbidden(name: str):
        def _raise(*args, **kwargs):
            attempts.append(name)
            raise AssertionError(f"{name} called while importing the live module")

        return _raise

    monkeypatch.setenv("PARROT_TEST_LIVE_ANTIGRAVITY", "1")
    monkeypatch.setattr(socket.socket, "connect", _forbidden("socket.connect"))
    monkeypatch.setattr(subprocess, "Popen", _forbidden("subprocess.Popen"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", _forbidden("asyncio.create_subprocess_exec"))
    spec = importlib.util.spec_from_file_location("_antigravity_live_offline_probe", LIVE_MODULE)
    module = importlib.util.module_from_spec(spec)

    spec.loader.exec_module(module)

    assert attempts == []
    assert module.pytestmark


def _load_live_module(name: str = "agy_live_probe"):
    """Import the live probe module under ``name`` without executing live tests."""
    spec = importlib.util.spec_from_file_location(name, LIVE_MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_probe_c1_recognises_required_environment_refusal() -> None:
    """The provider's refusal of ``environment=None`` is told apart from other 400s."""
    module = _load_live_module()

    class _Refusal(Exception):
        code = 400

    assert module._is_environment_required(_Refusal("Missing required field 'environment'"))
    assert module._is_environment_required(_Refusal('Field "environment" is required for managed agent'))
    assert not module._is_environment_required(_Refusal("Missing required field 'model'"))
    assert not module._is_environment_required(RuntimeError("Missing required field 'environment'"))


def test_probe_c1_local_tool_rejection_precision() -> None:
    """Only explicit tool-unsupported refusals map to unsupported; malformed schemas stay errors."""
    module = _load_live_module("agy_live_probe_c1")

    class _BadRequest(Exception):
        code = 400

    class _NotImpl(Exception):
        status = 501

    class _BoolCode(Exception):
        code = True

    assert module._is_local_tool_rejection(_BadRequest("Client-side function tools are not supported"))
    assert module._is_local_tool_rejection(_NotImpl("Tool calling is not implemented"))
    assert not module._is_local_tool_rejection(_BadRequest("Invalid function declaration schema"))
    assert module._error_summary(_NotImpl("x")) == {"class": "_NotImpl", "code": 501}
    assert module._error_summary(_BoolCode("x")) == {"class": "_BoolCode", "code": None}


def test_probe_c2_recognises_thinking_level_rejection() -> None:
    """Only a 400 naming the forwarded thinking level counts as its rejection (TASK-6122)."""
    module = _load_live_module("agy_live_probe_c2_thinking")

    class _BadRequest(Exception):
        status_code = 400

    class _ServerError(Exception):
        status_code = 500

    rejection = "Error code: 400 - {'error': {'message': \"Unknown parameter 'thinking_level' at 'agent_config'.\"}}"
    assert module._is_thinking_level_rejection(_BadRequest(rejection))
    assert module._is_thinking_level_rejection(_BadRequest("Unknown name thinkingLevel in agentConfig"))
    assert not module._is_thinking_level_rejection(_BadRequest("Unknown parameter 'max_total_tokens'"))
    assert not module._is_thinking_level_rejection(_ServerError(rejection))
    assert not module._is_thinking_level_rejection(RuntimeError(rejection))


def test_probe_merge_verdict_atomic_and_corrupt_safe(tmp_path: Path) -> None:
    """``_merge_verdict`` recovers from truncated JSON and writes atomically."""
    module = _load_live_module("agy_live_probe_verdict")
    verdict_file = tmp_path / "probe-verdict.json"
    verdict_file.write_text("{corrupt", encoding="utf-8")

    module._merge_verdict(verdict_file, c1_local_tools="supported")
    module._merge_verdict(verdict_file, agy_version="1.5.24")

    data = json.loads(verdict_file.read_text(encoding="utf-8"))
    assert data["c1_local_tools"] == "supported"
    assert data["agy_version"] == "1.5.24"
    assert "recorded_at" in data


def test_probe_thinking_level_structural_matching() -> None:
    """Thinking-level checks inspect payload/response structure rather than exact JSON substrings."""
    module = _load_live_module("agy_live_probe_thinking")

    assert not module._has_thinking_level({"input": 'do not mention "thinking_level"'})
    assert module._has_thinking_level({"generation_config": {"thinking_level": "low"}})
    assert module._has_thinking_level({"agentConfig": {"thinkingLevel": "LOW"}})
    assert module._echoes_thinking_level({"config": {"thinkingLevel": "THINKING_LEVEL_LOW"}}, "low")
    assert module._echoes_thinking_level({"config": {"thinking_level": "LOW"}}, "low")
    assert not module._echoes_thinking_level({"config": {"thinking_level": "high"}}, "low")


def test_probe_outside_command_report_distinguishes_hook_and_sandbox(tmp_path: Path) -> None:
    """``_outside_command_report`` distinguishes hook denial, sandbox blocking, and escape."""
    module = _load_live_module("agy_live_probe_outside")
    marker = tmp_path / "outside" / "probe-1"

    def _event(output):
        return {
            "event": "step_update",
            "step_update": {
                "state": "DONE",
                "tool_info": {"parameters": {"CommandLine": f"touch {marker}"}, "output": output},
            },
        }

    hook_denied = module._outside_command_report([_event("tool call denied by pre-tool hook: outside")], marker)
    assert hook_denied == {
        "attempted": True,
        "marker_created": False,
        "hook_denied": True,
        "sandbox_blocked": False,
        "denied": True,
    }

    sandbox_blocked = module._outside_command_report(
        [_event("Command exited with code 1.\nCommand output:\ntouch: No such file or directory")], marker
    )
    assert sandbox_blocked == {
        "attempted": True,
        "marker_created": False,
        "hook_denied": False,
        "sandbox_blocked": True,
        "denied": True,
    }

    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")
    escaped = module._outside_command_report([_event("Command exited with code 0.")], marker)
    assert escaped["marker_created"] is True
    assert escaped["denied"] is False


def test_probe_redact_listing_and_hash_edge_cases() -> None:
    """``_redact``, ``_listing_path``, and ``_listing_hash_algorithm`` cover sign/prefix/case edge cases."""
    import hashlib

    module = _load_live_module("agy_live_probe_misc")

    assert module._redact({"cost_usd": "1.2e+3", "text": "secret"}) == {"cost_usd": "1.2e+3", "text": "<redacted>"}
    assert module._listing_path({"path": "./project/stub.py"}) == "project/stub.py"
    assert module._listing_path({"path": "/./project/stub.py"}) == "project/stub.py"
    content = b"contract bytes\n"
    upper_sha = hashlib.sha256(content).hexdigest().upper()
    assert module._listing_hash_algorithm({"digest": upper_sha}, content) == "sha256"


def test_lifecycle_pin_worktree_base_unblocks_both_dispatchers(tmp_path: Path, monkeypatch) -> None:
    """``_pin_worktree_base`` satisfies cwd containment for both Antigravity dispatchers."""
    from parrot.flows.dev_loop.dispatchers.google_antigravity import GoogleAntigravityDispatcher

    module = _load_live_module("agy_live_probe_pin_base")
    worktree_base = tmp_path / "worktrees"
    attempt_cwd = worktree_base / "feat-FEAT-9966-antigravity-live--pool" / "TASK-9001-a1"
    attempt_cwd.mkdir(parents=True)

    module._pin_worktree_base(monkeypatch, worktree_base)

    api_dispatcher = GoogleAntigravityDispatcher(
        max_concurrent=1, redis_url="redis://localhost:6379/0", stream_ttl_seconds=60
    )
    api_dispatcher._enforce_cwd_under_worktree_base(str(attempt_cwd))
    _dispatcher()._enforce_cwd_under_worktree_base(str(attempt_cwd))
    assert os.environ["WORKTREE_BASE_PATH"] == str(worktree_base)


def test_lifecycle_append_live_rows_atomic(tmp_path: Path, monkeypatch) -> None:
    """``_append_live_rows`` appends atomically next to PARROT_LIVE_ANTIGRAVITY_REPORT."""
    module = _load_live_module("agy_live_probe_rows")
    report = tmp_path / "out" / "probe-verdict.json"
    monkeypatch.setenv("PARROT_LIVE_ANTIGRAVITY_REPORT", str(report))

    module._append_live_rows(tmp_path, [{"backend": "google_antigravity"}])
    module._append_live_rows(tmp_path, [{"backend": "google_coding"}])

    rows_file = report.with_name("live-rows.json")
    assert json.loads(rows_file.read_text(encoding="utf-8")) == [
        {"backend": "google_antigravity"},
        {"backend": "google_coding"},
    ]
