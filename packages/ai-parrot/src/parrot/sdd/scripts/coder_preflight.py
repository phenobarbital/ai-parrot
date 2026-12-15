"""``coder_preflight.py`` — host-side MCP handshake against the ``parrot-sdd-coder`` stdio server (HOTFIX).

The worker decides "parrot-sdd-coder unavailable" from its first-turn toolset, but MCP servers connect
asynchronously, so a missing tool is not proof of unavailability. This module verifies reachability the
only reliable way: it spawns the very ``parrot-sdd-coder`` entry of the primary checkout's ``.mcp.json``
and speaks a real newline-delimited JSON-RPC 2.0 handshake (``initialize`` + paginated ``tools/list``).

Import contract: stdlib + pydantic only at module level. ``parrot.sdd.scripts.native_claude_sandbox`` is
imported lazily inside the functions that need it, because ``feature_launcher``'s tmux child runs under
``python -S`` and must never import this module.

Usage:
    parrot sdd coder preflight [--worktree PATH] [--json] [--timeout SECONDS]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import signal
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

#: MCP server entry of the primary ``.mcp.json`` this preflight probes.
SERVER_NAME = "parrot-sdd-coder"
#: Tools the server must expose for the engine path to be usable at all.
REQUIRED_TOOLS = ("coder_begin_execution", "coder_plan")
#: Environment variable the launcher fills with ``PreflightResult.env_value()``.
PREFLIGHT_ENV = "PARROT_SDD_CODER_PREFLIGHT"
#: Environment variable overriding the default handshake timeout.
TIMEOUT_ENV = "PARROT_SDD_CODER_PREFLIGHT_TIMEOUT"
#: Default bound for the whole handshake, in seconds.
DEFAULT_TIMEOUT_S = 90.0
#: MCP protocol revision spoken by the handshake.
PROTOCOL_VERSION = "2025-06-18"

_LOGGER = logging.getLogger(__name__)
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]+")
#: Cap for the single-line reason carried by ``env_value()``.
_REASON_LIMIT = 200
#: Cap for the drained stderr tail kept for diagnostics.
_STDERR_TAIL_LIMIT = 64 * 1024
#: stdout StreamReader limit: tool lists can be long.
_STREAM_LIMIT = 4 * 1024 * 1024
#: Grace periods for the shutdown ladder, in seconds.
_CLOSE_GRACE_S = 5.0
_TERM_GRACE_S = 5.0


class PreflightResult(BaseModel):
    """Outcome of one ``parrot-sdd-coder`` reachability probe."""

    model_config = ConfigDict(frozen=True)

    reachable: bool
    reason: str = ""
    tools: tuple[str, ...] = ()
    elapsed_s: float = 0.0

    def env_value(self) -> str:
        """Render the value exported as ``PARROT_SDD_CODER_PREFLIGHT``.

        Returns:
            ``"reachable"`` or ``"unreachable:<reason>"`` where the reason is a single line,
            stripped of control characters and capped at 200 characters.
        """
        if self.reachable:
            return "reachable"
        reason = _CONTROL_CHARACTERS.sub(" ", self.reason).strip()
        if len(reason) > _REASON_LIMIT:
            reason = reason[:_REASON_LIMIT]
        return f"unreachable:{reason}"


def _sanitize_reason(text: str) -> str:
    """Collapse ``text`` to one printable line capped at the reason limit."""
    cleaned = _CONTROL_CHARACTERS.sub(" ", text).strip()
    return cleaned[:_REASON_LIMIT]


def _tail(buffer: bytearray, data: bytes) -> None:
    """Append ``data`` to a bounded tail buffer, keeping only its newest bytes."""
    buffer.extend(data)
    if len(buffer) > _STDERR_TAIL_LIMIT:
        del buffer[: len(buffer) - _STDERR_TAIL_LIMIT]


def _last_stderr_line(stderr_tail: bytes) -> str:
    """Return the last non-empty printable line of the drained stderr tail."""
    for line in reversed(stderr_tail.decode("utf-8", errors="replace").splitlines()):
        if line.strip():
            return _sanitize_reason(line)
    return ""


def _jsonrpc(request_id: int, method: str, params: Mapping[str, Any]) -> bytes:
    """Encode one JSON-RPC 2.0 request as a single newline-terminated line."""
    return (json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}) + "\n").encode("utf-8")


def _jsonrpc_notification(method: str) -> bytes:
    """Encode one JSON-RPC 2.0 notification as a single newline-terminated line."""
    return (json.dumps({"jsonrpc": "2.0", "method": method}) + "\n").encode("utf-8")


async def _read_message(reader: asyncio.StreamReader) -> tuple[dict[str, Any] | None, bool]:
    """Read one stdout line; return ``(message, eof)``.

    The real server imports parrot and ``navconfig`` may print startup banners to stdout before the
    protocol starts; any line that is not a JSON object is ignored (``(None, False)``). EOF is
    reported separately (``(None, True)``) so the caller can tell a dead server from a banner.
    """
    line = await reader.readline()
    if not line:
        return None, True
    try:
        message = json.loads(line)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, False
    return (message if isinstance(message, dict) else None), False


async def _await_response(
    reader: asyncio.StreamReader, request_id: int, method: str
) -> tuple[dict[str, Any] | None, str | None]:
    """Read stdout until the response for ``request_id`` arrives.

    Args:
        reader: The server's stdout stream.
        request_id: The JSON-RPC id to wait for.
        method: The method name, used only in error details.

    Returns:
        ``(result, None)`` on success, ``(None, detail)`` on EOF, a JSON-RPC error response or a
        malformed result. Banner lines and messages without a matching id are skipped.
    """
    while True:
        message, eof = await _read_message(reader)
        if eof:
            return None, f"no response to {method}"
        if message is None or message.get("id") != request_id:
            continue
        if "error" in message:
            return None, f"{method} error: {_sanitize_reason(json.dumps(message['error']))}"
        result = message.get("result")
        if not isinstance(result, dict):
            return None, f"{method} result is not an object"
        return result, None


async def _shutdown(process: asyncio.subprocess.Process) -> None:
    """Terminate the server: close stdin, then SIGTERM, then SIGKILL the process group.

    The process group is killed so grandchildren die too; a ``ProcessLookupError`` at any rung means
    the server is already gone. Never leaves a child behind.
    """
    if process.stdin is not None:
        try:
            process.stdin.close()
        except (BrokenPipeError, ConnectionError, OSError):
            pass
    try:
        await asyncio.wait_for(process.wait(), timeout=_CLOSE_GRACE_S)
        return
    except asyncio.TimeoutError:
        pass
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        await asyncio.wait_for(process.wait(), timeout=_TERM_GRACE_S)
        return
    except asyncio.TimeoutError:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        await asyncio.wait_for(process.wait(), timeout=_TERM_GRACE_S)
    except asyncio.TimeoutError:
        _LOGGER.error("coder preflight: server pid %s survived SIGKILL", process.pid)


async def _handshake(process: asyncio.subprocess.Process, stderr_tail: bytearray) -> PreflightResult:
    """Run the initialize + paginated tools/list exchange against a spawned server."""
    assert process.stdin is not None and process.stdout is not None  # noqa: S101 — piped by probe_server
    reader = process.stdout
    process.stdin.write(
        _jsonrpc(
            1,
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "parrot-sdd-preflight", "version": "1"},
            },
        )
    )
    await process.stdin.drain()
    _, error = await _await_response(reader, 1, "initialize")
    if error is not None:
        return PreflightResult(reachable=False, reason=f"protocol:{error}")
    process.stdin.write(_jsonrpc_notification("notifications/initialized"))
    await process.stdin.drain()
    tools: list[str] = []
    cursor: str | None = None
    request_id = 2
    while True:
        params: dict[str, Any] = {"cursor": cursor} if cursor is not None else {}
        process.stdin.write(_jsonrpc(request_id, "tools/list", params))
        await process.stdin.drain()
        result, error = await _await_response(reader, request_id, "tools/list")
        if error is not None:
            return PreflightResult(reachable=False, reason=f"protocol:{error}")
        assert result is not None  # noqa: S101 — error is None here
        entries = result.get("tools", [])
        if not isinstance(entries, list):
            return PreflightResult(reachable=False, reason="protocol:tools/list tools is not a list")
        tools.extend(
            entry["name"] for entry in entries if isinstance(entry, dict) and isinstance(entry.get("name"), str)
        )
        next_cursor = result.get("nextCursor")
        if not isinstance(next_cursor, str) or not next_cursor:
            break
        cursor = next_cursor
        request_id += 1
    missing = [name for name in REQUIRED_TOOLS if name not in tools]
    if missing:
        return PreflightResult(reachable=False, reason=f"missing_tools:{','.join(missing)}", tools=tuple(tools))
    return PreflightResult(reachable=True, tools=tuple(tools))


async def probe_server(
    server: Mapping[str, Any], *, environ: Mapping[str, str], cwd: Path, timeout_s: float
) -> PreflightResult:
    """Spawn one MCP stdio server entry and verify it answers the handshake with the required tools.

    Args:
        server: The ``mcpServers[parrot-sdd-coder]`` entry (``command``, ``args``, optional ``cwd``/``env``).
        environ: The environment used for ``${VAR}`` expansion and as the child environment base.
        cwd: Fallback working directory when the entry has no ``cwd``.
        timeout_s: Bound for the whole exchange, in seconds.

    Returns:
        A :class:`PreflightResult`; ``reachable`` only when the server answered ``initialize`` and a
        (possibly paginated) ``tools/list`` exposing every :data:`REQUIRED_TOOLS` name.
    """
    from parrot.sdd.scripts import native_claude_sandbox  # noqa: PLC0415 — lazy: see module docstring

    started = time.monotonic()
    command = server.get("command")
    if not isinstance(command, str) or not command:
        return PreflightResult(reachable=False, reason="invalid_config:missing command")
    raw_args = server.get("args", [])
    if not isinstance(raw_args, list) or not all(isinstance(argument, str) for argument in raw_args):
        return PreflightResult(reachable=False, reason="invalid_config:args must be a list of strings")
    argv = [native_claude_sandbox._expand_mcp_argument(value, environ) for value in (command, *raw_args)]
    raw_cwd = server.get("cwd")
    if raw_cwd is not None and not isinstance(raw_cwd, str):
        return PreflightResult(reachable=False, reason="invalid_config:cwd must be a string")
    working_directory = Path(native_claude_sandbox._expand_mcp_argument(raw_cwd, environ)) if raw_cwd else Path(cwd)
    raw_env = server.get("env", {})
    if not isinstance(raw_env, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in raw_env.items()
    ):
        return PreflightResult(reachable=False, reason="invalid_config:env must be a string mapping")
    child_env = dict(environ)
    child_env.update(
        {key: native_claude_sandbox._expand_mcp_argument(value, environ) for key, value in raw_env.items()}
    )
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=_STREAM_LIMIT,
            cwd=working_directory,
            env=child_env,
            start_new_session=True,
        )
    except OSError as exc:
        return PreflightResult(
            reachable=False,
            reason=f"spawn_failed:{_sanitize_reason(str(exc))}",
            elapsed_s=time.monotonic() - started,
        )
    stderr_tail = bytearray()
    assert process.stderr is not None  # noqa: S101 — piped above
    drain = asyncio.create_task(_drain_stderr(process.stderr, stderr_tail))
    try:
        result = await asyncio.wait_for(_handshake(process, stderr_tail), timeout=timeout_s)
    except asyncio.TimeoutError:
        result = PreflightResult(reachable=False, reason=f"timeout:{timeout_s:g}s")
    except (BrokenPipeError, ConnectionResetError):
        code = process.returncode if process.returncode is not None else "?"
        suffix = f" {_last_stderr_line(bytes(stderr_tail))}" if stderr_tail else ""
        result = PreflightResult(reachable=False, reason=f"exited:{code}{suffix}")
    finally:
        await _shutdown(process)
        drain.cancel()
        try:
            await drain
        except asyncio.CancelledError:
            pass
    if not result.reachable and result.reason.startswith("protocol:no response") and process.returncode is not None:
        # The server died mid-handshake: report the exit, not the truncated protocol exchange.
        suffix = f" {_last_stderr_line(bytes(stderr_tail))}" if stderr_tail else ""
        result = result.model_copy(update={"reason": f"exited:{process.returncode}{suffix}"})
    return result.model_copy(update={"elapsed_s": time.monotonic() - started})


async def _drain_stderr(reader: asyncio.StreamReader, tail: bytearray) -> None:
    """Drain the server's stderr concurrently into a bounded tail buffer."""
    while True:
        chunk = await reader.read(4096)
        if not chunk:
            return
        _tail(tail, chunk)


def _resolve_timeout(timeout_s: float | None, environ: Mapping[str, str]) -> float:
    """Resolve the handshake timeout: argument, else ``TIMEOUT_ENV``, else the default.

    A malformed environment value falls back to the default.
    """
    if timeout_s is not None:
        return timeout_s
    raw = environ.get(TIMEOUT_ENV)
    if raw:
        try:
            return float(raw)
        except ValueError:
            _LOGGER.warning(
                "coder preflight: malformed %s=%r; using default %.0fs", TIMEOUT_ENV, raw, DEFAULT_TIMEOUT_S
            )
    return DEFAULT_TIMEOUT_S


def run_coder_preflight(
    worktree: Path, *, environ: Mapping[str, str] | None = None, timeout_s: float | None = None
) -> PreflightResult:
    """Verify the primary checkout's ``parrot-sdd-coder`` entry answers an MCP handshake.

    Args:
        worktree: A path inside the linked worker worktree (the primary checkout is derived from it).
        environ: Environment for ``${VAR}`` expansion and the child; defaults to ``os.environ``.
        timeout_s: Handshake bound in seconds; defaults to ``TIMEOUT_ENV`` then ``DEFAULT_TIMEOUT_S``.

    Returns:
        A :class:`PreflightResult`; never raises for an unreachable server.
    """
    from parrot.sdd.scripts import native_claude_sandbox  # noqa: PLC0415 — lazy: see module docstring

    environment: Mapping[str, str] = os.environ if environ is None else environ
    try:
        document = native_claude_sandbox.load_prefix_mcp_config(worktree)
    except RuntimeError as exc:
        result = PreflightResult(reachable=False, reason=f"invalid_config:{_sanitize_reason(str(exc))}")
        _LOGGER.warning("coder preflight: %s", result.env_value())
        return result
    servers = document.get("mcpServers")
    entry = servers.get(SERVER_NAME) if isinstance(servers, dict) else None
    if not isinstance(entry, dict):
        result = PreflightResult(reachable=False, reason="not_configured")
        _LOGGER.info("coder preflight: %s", result.env_value())
        return result
    primary = native_claude_sandbox._native_roots(worktree)[2]
    bound = _resolve_timeout(timeout_s, environment)
    result = asyncio.run(probe_server(entry, environ=environment, cwd=primary, timeout_s=bound))
    _LOGGER.info("coder preflight: %s (%.1fs)", result.env_value(), result.elapsed_s)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """Serve ``parrot sdd coder preflight``: exit 0 when reachable, 3 when unreachable, 2 outside a worker worktree."""
    parser = argparse.ArgumentParser(
        description="Verify parrot-sdd-coder answers an MCP handshake (initialize + tools/list)."
    )
    parser.add_argument(
        "--worktree",
        type=Path,
        default=Path.cwd(),
        help="Path inside the linked worker worktree (default: current directory).",
    )
    parser.add_argument("--json", action="store_true", help="Print the PreflightResult JSON.")
    parser.add_argument("--timeout", type=float, default=None, metavar="SECONDS", help="Handshake bound.")
    args = parser.parse_args(argv)
    try:
        result = run_coder_preflight(args.worktree, timeout_s=args.timeout)
    except ValueError as exc:
        # Not a linked worker worktree (e.g. the primary checkout): nothing was verified either way, so this is an
        # error rather than an "unreachable" verdict; the sdd-worker's step-0 rule then waits and STOPs, never falls back.
        print(f"parrot-sdd-coder preflight: {exc} (run it from inside a linked worker worktree)", file=sys.stderr)
        return 2
    if args.json:
        print(result.model_dump_json())
    else:
        print(
            f"parrot-sdd-coder preflight: {result.env_value()} " f"({len(result.tools)} tools, {result.elapsed_s:.1f}s)"
        )
    return 0 if result.reachable else 3


if __name__ == "__main__":
    sys.exit(main())
