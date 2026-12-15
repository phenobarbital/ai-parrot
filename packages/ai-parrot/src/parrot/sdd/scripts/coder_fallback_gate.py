"""Coder fallback gate: PreToolUse gate and PostToolUse engine mark for ``sdd-worker`` sessions.

While the launcher verified ``parrot-sdd-coder`` reachable (``PARROT_SDD_CODER_PREFLIGHT=reachable``), the sequential
fallback (editing code, closing tasks) is refused until the engine has answered in this session. The PostToolUse
``mark`` mode records the engine outcome; the PreToolUse ``gate`` mode consults it.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from parrot.sdd.scripts.coder_preflight import PREFLIGHT_ENV

logger = logging.getLogger(__name__)

MARK_DIR = Path(".sdd-coder") / "fallback-gate"
ENGINE_TOOLS = (
    "mcp__parrot-sdd-coder__coder_begin_execution",
    "mcp__parrot-sdd-coder__coder_plan",
)
FALLBACK_ERROR_CODES = frozenset({"roster_empty"})
EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
#: fallback-only Bash commands, as word sequences (``close_task.sh`` is matched on the basename of one word).
FALLBACK_COMMANDS: tuple[tuple[str, ...], ...] = (
    ("parrot", "sdd", "task", "close"),
    ("parrot", "sdd", "lint", "apply"),
)
FALLBACK_SCRIPTS = ("close_task.sh",)
_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
REASON = (
    "parrot-sdd-coder was verified reachable when this worker was launched (PARROT_SDD_CODER_PREFLIGHT=reachable) "
    "and no coder_begin_execution has succeeded in this session yet, so the sequential fallback is not allowed. "
    "MCP servers connect asynchronously: wait for the mcp__parrot-sdd-coder__ tools (one `sleep 15` Bash call, "
    "then check again, at most 2 minutes), then call coder_begin_execution. If they never arrive, STOP and report."
)


def worktree_root(cwd: str | Path) -> Path:
    """Return the git top-level of ``cwd`` (5 s timeout), or ``cwd`` itself when git cannot answer."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        top = proc.stdout.strip()
        if proc.returncode == 0 and top:
            return Path(top)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path(cwd)


def mark_path(root: Path, session_id: str) -> Path:
    """Return the mark file of ``session_id`` under ``root``; ``ValueError`` for an unsafe session id."""
    if not isinstance(session_id, str) or not _SESSION_RE.match(session_id):
        raise ValueError(f"invalid session id: {session_id!r}")
    return root / MARK_DIR / f"{session_id}.json"


def _envelope(tool_response: Any) -> dict[str, Any] | None:
    """Parse an MCP result into the ``{"status", "data", "error"}`` envelope, or ``None``."""
    value = tool_response
    if isinstance(value, dict) and "content" in value:
        value = value["content"]
    if isinstance(value, list):
        text = None
        for item in value:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                break
        value = text
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def engine_outcome(tool_name: str, tool_response: Any) -> tuple[str, str] | None:
    """Classify an engine tool result as ``("engine" | "engine_fallback", reason)`` or ``None``."""
    if tool_name not in ENGINE_TOOLS:
        return None
    env = _envelope(tool_response)
    if env is None:
        return None
    is_begin = tool_name.endswith("coder_begin_execution")
    if env.get("status") == "ok":
        data = env.get("data")
        if is_begin and isinstance(data, dict) and data.get("fallback_required"):
            return "engine_fallback", str(data.get("fallback_reason") or "fallback_required")
        return "engine", ""
    error = env.get("error")
    if not is_begin and isinstance(error, dict) and error.get("code") in FALLBACK_ERROR_CODES:
        return "engine_fallback", str(error["code"])
    return None


def _read_mark(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def record_mark(payload: dict[str, Any]) -> Path | None:
    """PostToolUse: persist the engine outcome for this session atomically; ``None`` when nothing to record."""
    outcome = engine_outcome(str(payload.get("tool_name") or ""), payload.get("tool_response"))
    if outcome is None:
        return None
    state, reason = outcome
    root = worktree_root(payload.get("cwd") or os.getcwd())
    path = mark_path(root, str(payload.get("session_id") or ""))
    if state == "engine":
        existing = _read_mark(path)
        if existing is not None and existing.get("state") in ("engine", "engine_fallback"):
            return path
    record = {
        "schema": 1,
        "session_id": payload["session_id"],
        "state": state,
        "reason": reason,
        "tool": payload.get("tool_name"),
        "preflight": os.environ.get(PREFLIGHT_ENV, ""),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".mark-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def _deny(reason: str = REASON) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _fail_closed(exc: BaseException) -> dict[str, Any]:
    return _deny(f"coder fallback gate could not verify the engine state ({type(exc).__name__}: {exc})")


def _segments(command: str) -> list[list[str]]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    segments: list[list[str]] = [[]]
    for word in lexer:
        if set(word) <= set(";&|()"):
            segments.append([])
        else:
            segments[-1].append(word)
    return [s for s in segments if s]


def _is_fallback_command(command: str) -> bool:
    for words in _segments(command):
        while words and _ASSIGNMENT_RE.match(words[0]):
            words = words[1:]
        for index, word in enumerate(words):
            if Path(word).name in FALLBACK_SCRIPTS:
                return True
            for seq in FALLBACK_COMMANDS:
                if tuple(words[index : index + len(seq)]) == seq and Path(word).name == seq[0]:
                    return True
    return False


def _edit_target(payload: dict[str, Any]) -> str | None:
    tool_input = payload.get("tool_input") or {}
    key = "notebook_path" if payload.get("tool_name") == "NotebookEdit" else "file_path"
    value = tool_input.get(key)
    return value if isinstance(value, str) and value else None


def _evaluate(payload: dict[str, Any]) -> dict[str, Any]:
    session_id = str(payload.get("session_id") or "")
    cwd = payload.get("cwd") or os.getcwd()
    root = worktree_root(cwd)
    mark = _read_mark(mark_path(root, session_id))
    if mark is not None and mark.get("state") in ("engine", "engine_fallback"):
        return {}
    tool = payload.get("tool_name")
    if tool in EDIT_TOOLS:
        target = _edit_target(payload)
        if target is None:
            return {}
        resolved = Path(target)
        if not resolved.is_absolute():
            resolved = Path(cwd) / resolved
        resolved = Path(os.path.realpath(resolved))
        real_root = Path(os.path.realpath(root))
        if resolved != real_root and real_root not in resolved.parents:
            return {}
        sdd_dir = real_root / "sdd"
        if resolved == sdd_dir or sdd_dir in resolved.parents:
            return {}
        return _deny()
    if tool == "Bash":
        command = (payload.get("tool_input") or {}).get("command")
        if isinstance(command, str) and _is_fallback_command(command):
            return _deny()
    return {}


def gate_decision(payload: dict[str, Any], *, environ: Mapping[str, str]) -> dict[str, Any]:
    """PreToolUse: deny fallback-only actions while the engine was verified reachable and has not answered."""
    if environ.get(PREFLIGHT_ENV) != "reachable":
        return {}
    try:
        return _evaluate(payload)
    except Exception as exc:  # noqa: BLE001 — fail closed while the gate is active
        return _fail_closed(exc)


def main(argv: Sequence[str] | None = None) -> None:
    """Serve the gate (PreToolUse) or mark (PostToolUse) hook: stdin payload, one JSON line out, always exit 0."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("gate", "mark"))
    parser.add_argument("--hook", action="store_true", required=True)
    args = parser.parse_args(argv)
    if args.mode == "mark":
        try:
            payload = json.load(sys.stdin)
            if isinstance(payload, dict):
                record_mark(payload)
        except Exception as exc:  # noqa: BLE001 — a mark failure must never break the session
            sys.stderr.write(f"coder fallback gate: mark skipped ({type(exc).__name__}: {exc})\n")
        sys.stdout.write("{}\n")
        return
    result: dict[str, Any]
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("payload is not a JSON object")
        result = gate_decision(payload, environ=os.environ)
    except Exception as exc:  # noqa: BLE001
        result = _fail_closed(exc) if os.environ.get(PREFLIGHT_ENV) == "reachable" else {}
    sys.stdout.write(json.dumps(result) + "\n")


if __name__ == "__main__":
    main()
