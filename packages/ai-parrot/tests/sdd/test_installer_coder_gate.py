"""Installer baking of the coder fallback gate / mark hook lines."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from parrot.sdd import installer

BAKED = "'/venv/bin/parrot' sdd worktree guard --hook || exit 2"


def _payload(tmp_path: Path, text: str, monkeypatch: pytest.MonkeyPatch) -> dict:
    (tmp_path / "agent.md").write_text(text, encoding="utf-8")
    monkeypatch.setattr(installer, "_assets_root", lambda: tmp_path)
    return {"source": "agent.md"}


def test_commands_bare_and_baked() -> None:
    assert installer.coder_gate_hook_commands(installer.GUARD_HOOK_LINE) == (
        installer.CODER_GATE_HOOK_LINE,
        installer.CODER_MARK_HOOK_LINE,
    )
    assert installer.coder_gate_hook_commands(BAKED) == (
        "'/venv/bin/parrot' sdd hooks coder-gate --hook || [ \"${PARROT_SDD_CODER_PREFLIGHT:-}\" != reachable ] || exit 2",
        "'/venv/bin/parrot' sdd hooks coder-mark --hook || true",
    )


def test_guard_hook_command_bare_in_project_venv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """portable=None, launcher off, root containing sys.prefix → bare; portable=False → baked."""
    monkeypatch.setattr(installer, "managed_launcher_on_path", lambda: False)
    monkeypatch.setattr(installer.sys, "prefix", str(tmp_path / ".venv"))
    assert installer.guard_hook_command(portable=None, root=tmp_path) == (installer.GUARD_HOOK_LINE, "bare")
    assert installer.dangerous_hook_command(portable=None, root=tmp_path) == (installer.DANGEROUS_HOOK_LINE, "bare")
    assert installer.agy_hook_command(portable=None, root=tmp_path) == (installer.AGY_HOOK_LINE, "bare")
    assert installer.guard_hook_command(portable=False, root=tmp_path)[1] == "baked"
    assert installer.guard_hook_command(portable=None)[1] == "baked"
    assert installer.guard_hook_command(portable=None, root=tmp_path / "other")[1] == "baked"


def test_baked_render_replaces_all_three_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = (
        f"- command: '{installer.GUARD_HOOK_LINE}'\n- command: '{installer.CODER_GATE_HOOK_LINE}'\n"
        f"- command: '{installer.CODER_MARK_HOOK_LINE}'\n"
    )
    entry = _payload(tmp_path, text, monkeypatch)
    out = installer._rendered_payload(entry, "/v/parrot sdd worktree guard --hook || exit 2").decode()
    assert (
        '/v/parrot sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2' in out
    )
    assert "/v/parrot sdd hooks coder-mark --hook || true" in out
    assert "'parrot sdd" not in out


def test_bare_and_coder_free_payloads_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = f"a: '{installer.GUARD_HOOK_LINE}'\nb: '{installer.CODER_GATE_HOOK_LINE}'\n"
    entry = _payload(tmp_path, text, monkeypatch)
    assert installer._rendered_payload(entry, installer.GUARD_HOOK_LINE) == text.encode()
    plain = f"a: '{installer.GUARD_HOOK_LINE}'\n"
    entry = _payload(tmp_path, plain, monkeypatch)
    assert (
        installer._rendered_payload(entry, BAKED)
        == plain.replace(installer.GUARD_HOOK_LINE, BAKED.replace("'", "''")).encode()
    )


def test_coder_gate_line_fails_closed_only_when_reachable() -> None:
    """A failing gate command blocks (exit 2) only when PARROT_SDD_CODER_PREFLIGHT=reachable."""
    test_cases = [
        ("false", "reachable", 2),  # gate fails + preflight=reachable → deny (exit 2)
        ("false", "", 0),  # gate fails + no preflight → allow (exit 0)
        ("true", "reachable", 0),  # gate succeeds → allow (exit 0)
    ]
    for cmd, preflight, expected in test_cases:
        line = installer.CODER_GATE_HOOK_LINE.replace("parrot sdd hooks coder-gate --hook", cmd)
        env = {**os.environ, "PARROT_SDD_CODER_PREFLIGHT": preflight}
        result = subprocess.run(["sh", "-c", line], env=env)
        assert (
            result.returncode == expected
        ), f"cmd={cmd}, preflight={preflight}, expected={expected}, got={result.returncode}"
